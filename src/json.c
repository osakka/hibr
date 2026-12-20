#include "pri.h"
#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct jp { const char *p; int bad; int dep; };

/* Skip JSON whitespace. */
void j_ws(struct jp *j)
{
	while (*j->p == ' ' || *j->p == '\t' || *j->p == '\n' || *j->p == '\r')
		j->p++;
}

/* Read the four hex digits of a \u escape at p: 1 with *u set, 0 when
   there are not four. */
int j_hex4(const char *p, unsigned *u)
{
	int i;

	*u = 0;
	for (i = 0; i < 4; i++) {
		if (!isxdigit((unsigned char)p[i]))
			return 0;
		*u = *u * 16 + (unsigned)(isdigit((unsigned char)p[i]) ?
					  p[i] - '0' :
					  (tolower((unsigned char)p[i]) - 'a' + 10));
	}
	return 1;
}

/* Pass over JSON whitespace. */
const char *hibr_jws(const char *p)
{
	while (*p == ' ' || *p == '\t' || *p == '\n' || *p == '\r')
		p++;
	return p;
}

/* Read the quoted JSON string at p into o, every escape resolved and a
   \u surrogate pair as the one code point it names: just past the closing
   quote, or null. For a module reading a small JSON file of its own --
   lang, hcal and salat each wrote this out (Gitea #356). */
const char *hibr_jstr(const char *p, str *o)
{
	unsigned c, lo;

	o->n = 0;
	if (*p != '"')
		return 0;
	for (p++; *p && *p != '"'; p++) {
		if (*p != '\\') {
			s_ch(o, *p);
			continue;
		}
		switch (*++p) {
		case 'n': s_ch(o, '\n'); break;
		case 't': s_ch(o, '\t'); break;
		case 'r': s_ch(o, '\r'); break;
		case 'b': s_ch(o, '\b'); break;
		case 'f': s_ch(o, '\f'); break;
		case 'u':
			if (!j_hex4(p + 1, &c))
				return 0;
			p += 4;
			if (c >= 0xD800 && c < 0xDC00 && p[1] == '\\' && p[2] == 'u' &&
			    j_hex4(p + 3, &lo) && lo >= 0xDC00 && lo < 0xE000) {
				c = 0x10000 + ((c - 0xD800) << 10) + (lo - 0xDC00);
				p += 6;
			}
			u8put(o, c);
			break;
		case 0: return 0;
		default: s_ch(o, *p);
		}
	}
	if (*p != '"')
		return 0;
	s_add(o, "", 0);
	return p + 1;
}

/* Read a quoted JSON string, resolving escapes. */
char *j_str(struct jp *j)
{
	str o;
	unsigned u, lo;

	s_init(&o);
	if (*j->p != '"') {
		j->bad = 1;
		return o.p ? o.p : xs("");
	}
	j->p++;
	while (*j->p && *j->p != '"') {
		if (*j->p != '\\') {
			s_ch(&o, *j->p++);
			continue;
		}
		j->p++;
		switch (*j->p) {
		case 'n': s_ch(&o, '\n'); j->p++; break;
		case 't': s_ch(&o, '\t'); j->p++; break;
		case 'r': s_ch(&o, '\r'); j->p++; break;
		case 'b': s_ch(&o, '\b'); j->p++; break;
		case 'f': s_ch(&o, '\f'); j->p++; break;
		case 'u':
			j->p++;
			if (!j_hex4(j->p, &u)) {
				j->bad = 1;
				break;
			}
			j->p += 4;
			if (u >= 0xD800 && u <= 0xDBFF && j->p[0] == '\\' &&
			    j->p[1] == 'u' && j_hex4(j->p + 2, &lo) &&
			    lo >= 0xDC00 && lo <= 0xDFFF) {
				u = 0x10000 + ((u - 0xD800) << 10) + (lo - 0xDC00);
				j->p += 6;
			} else if ((u >= 0xD800 && u <= 0xDFFF) || !u) {
				lg(HIBR_LDBG, "json: \\u%04x has no character of its own; U+FFFD stands for it", u);
				u = 0xFFFD;
			}
			u8put(&o, u);
			break;
		default:
			if (*j->p)
				s_ch(&o, *j->p++);
			break;
		}
	}
	if (*j->p == '"')
		j->p++;
	else
		j->bad = 1;
	return o.p ? o.p : xs("");
}

/* Parse any JSON value into an entry. */
void j_val(struct jp *j, ent *e)
{
	str ix;
	char *k;
	ent *c;
	const char *b;

	j_ws(j);
	if (*j->p == '{' || *j->p == '[') {
		int arr = *j->p == '[';
		long n = 0;
		if (++j->dep > HIBR_DEPTH) {
			lg(HIBR_LERR, "json: nested more than %d deep", HIBR_DEPTH);
			j->bad = 1;
			j->dep--;
			return;
		}
		j->p++;
		e->ty = arr ? J_ARR : J_OBJ;
		j_ws(j);
		if (*j->p == (arr ? ']' : '}')) {
			j->p++;
			j->dep--;
			return;
		}
		for (;;) {
			j_ws(j);
			if (arr) {
				s_init(&ix);
				s_num(&ix, n++);
				k = ix.p;
			} else {
				k = j_str(j);
				j_ws(j);
				if (*j->p == ':')
					j->p++;
				else
					j->bad = 1;
			}
			c = mp_add(&e->map, &e->n, k);
			free(k);
			j_val(j, c);
			j_ws(j);
			if (*j->p == ',') {
				j->p++;
				continue;
			}
			if (*j->p == (arr ? ']' : '}')) {
				j->p++;
				j->dep--;
				return;
			}
			j->bad = 1;
			j->dep--;
			return;
		}
	}
	if (*j->p == '"') {
		e->ty = J_STR;
		free(e->s);
		e->s = j_str(j);
		return;
	}
	b = j->p;
	while (*j->p && !strchr(" \t\n\r,}]", *j->p))
		j->p++;
	free(e->s);
	e->s = xm((size_t)(j->p - b) + 1);
	memcpy(e->s, b, (size_t)(j->p - b));
	e->s[j->p - b] = 0;
	if (!strcmp(e->s, "true") || !strcmp(e->s, "false"))
		e->ty = J_BOOL;
	else if (!strcmp(e->s, "null"))
		e->ty = J_NULL;
	else if (j_isnum(e->s))
		e->ty = J_NUM;
	else if (*e->s == '-' || isdigit((unsigned char)*e->s)) {
		lg(HIBR_LDBG, "json: %s is not a JSON number; read as text, as an older hibr may have written it", e->s);
		e->ty = J_STR;
	} else
		j->bad = 1;
}

/* Read a quoted path key, as jq writes one: "a.b", a backslash taking the next character. */
const char *j_pquote(const char *p, str *b)
{
	p++;
	while (*p && *p != '"') {
		if (*p == '\\' && p[1])
			p++;
		s_ch(b, *p++);
	}
	if (*p == '"')
		p++;
	return p;
}

/* Split a jq-style path into subscript keys. */
int j_path(sh *s, const char *p, char ***out)
{
	vec *k = vb_get(s);
	str b;
	char **r;
	int n;

	s_init(&b);
	while (*p) {
		if (*p == '.') {
			p++;
			continue;
		}
		if (*p == '[') {
			p++;
			b.n = 0;
			if (*p == '"') {
				lg(HIBR_LDBG, "json: a quoted key in a path is the key whole, dots and all (Gitea #733)");
				p = j_pquote(p, &b);
			}
			while (*p && *p != ']')
				s_ch(&b, *p++);
			if (*p == ']')
				p++;
			v_add(k, ar_dup(s->xa, b.p ? b.p : "", b.n));
			continue;
		}
		b.n = 0;
		if (*p == '"')
			p = j_pquote(p, &b);
		while (*p && *p != '.' && *p != '[')
			s_ch(&b, *p++);
		v_add(k, ar_dup(s->xa, b.p ? b.p : "", b.n));
	}
	s_free(&b);
	n = (int)k->n;
	r = ar_alloc(s->xa, ((size_t)n + 1) * sizeof *r);
	memcpy(r, k->p, (size_t)n * sizeof *r);
	vb_put(s, k);
	*out = r;
	return n;
}

/* Decide whether a map should print as an array. */
int j_isarr(ent *m, size_t n, short ty)
{
	size_t i = 0;
	ent *e;

	if (ty == J_ARR)
		return 1;
	if (ty == J_OBJ)
		return 0;
	for (e = m; e; e = e->nx, i++) {
		const char *k = e->k;
		size_t d = 0;
		while (k[d] && isdigit((unsigned char)k[d]))
			d++;
		if (!d || k[d] || (size_t)atol(e->k) != i)
			return 0;
	}
	return n > 0;
}

/* Append a JSON-quoted string. */
void j_quote(str *o, const char *p)
{
	s_ch(o, '"');
	lg_jstr(o, p);
	s_ch(o, '"');
}

/* Write one value, recursing into containers. */
void j_out(str *o, ent *m, size_t n, const char *sc, short ty, int pretty,
	   int depth)
{
	ent *e;
	int arr;
	int i;

	if (!m) {
		if (ty == J_NUM || ty == J_BOOL || ty == J_NULL)
			s_cat(o, sc && *sc ? sc : "null");
		else if (ty == J_ARR)
			s_cat(o, "[]");
		else if (ty == J_OBJ)
			s_cat(o, "{}");
		else
			j_quote(o, sc ? sc : "");
		return;
	}
	arr = j_isarr(m, n, ty);
	s_ch(o, arr ? '[' : '{');
	for (e = m; e; e = e->nx) {
		if (pretty) {
			s_ch(o, '\n');
			for (i = 0; i <= depth; i++)
				s_cat(o, "  ");
		}
		if (!arr) {
			j_quote(o, e->k);
			s_ch(o, ':');
			if (pretty)
				s_ch(o, ' ');
		}
		j_out(o, e->map, e->n, e->s, e->ty, pretty, depth + 1);
		if (e->nx)
			s_ch(o, ',');
	}
	if (pretty && m) {
		s_ch(o, '\n');
		for (i = 0; i < depth; i++)
			s_cat(o, "  ");
	}
	s_ch(o, arr ? ']' : '}');
}

/* Name a JSON type. */
const char *j_tname(short ty, ent *m)
{
	if (m)
		return ty == J_ARR ? "array" : "object";
	switch (ty) {
	case J_NUM: return "number";
	case J_BOOL: return "boolean";
	case J_NULL: return "null";
	case J_ARR: return "array";
	case J_OBJ: return "object";
	}
	return "string";
}

/* Whether text is a JSON number as RFC 8259 writes one: -? then 0 or a
   digit run not starting with 0, then .digits?, then e[+-]digits? -- so
   007, 1., .5, 1.2.3 and +1 are not (Gitea #676). */
int j_isnum(const char *p)
{
	if (*p == '-')
		p++;
	if (*p == '0')
		p++;
	else if (*p >= '1' && *p <= '9')
		while (isdigit((unsigned char)*p))
			p++;
	else
		return 0;
	if (*p == '.') {
		if (!isdigit((unsigned char)*++p))
			return 0;
		while (isdigit((unsigned char)*p))
			p++;
	}
	if (*p == 'e' || *p == 'E') {
		p++;
		if (*p == '+' || *p == '-')
			p++;
		if (!isdigit((unsigned char)*p))
			return 0;
		while (isdigit((unsigned char)*p))
			p++;
	}
	return !*p;
}

/* Guess the JSON type of a literal: a value that is not a JSON number is
   a string, so what is emitted always parses. */
short j_guess(const char *v)
{
	if (!strcmp(v, "true") || !strcmp(v, "false"))
		return J_BOOL;
	if (!strcmp(v, "null"))
		return J_NULL;
	return j_isnum(v) ? J_NUM : J_STR;
}

/* Parse into a subscripted target, name[k]..., replacing what was there;
   0 when the name holds no subscript after all. Takes root's contents. */
int j_parsep(sh *s, char *nm, ent *root)
{
	vec *ks = vb_get(s);
	char *ke, *br = bi_keys(s, nm, s->amask ? s->amask[2] : 0, ks, &ke);
	var *v;
	ent *e;

	if (!br || !ks->n) {
		if (br)
			bi_unkeys(br, ke);
		vb_put(s, ks);
		return 0;
	}
	e = v_path(s, nm, (char **)ks->p, (int)ks->n, 1);
	v = v_find(s, nm);
	if (v)
		v->am = 1;
	if (e) {
		mp_free(e->map);
		free(e->s);
		e->map = root->map;
		e->n = root->n;
		e->ty = root->ty;
		e->s = root->s ? root->s : xs("");
		lg(HIBR_LDBG, "json parsed into %s at depth %d", nm,
		   (int)ks->n);
	} else {
		mp_free(root->map);
		free(root->s);
	}
	bi_unkeys(br, ke);
	vb_put(s, ks);
	return 1;
}

/* json set into a subscripted target, name[k]...: the target's keys and
   then the path's, split as every other subscripted name is (Gitea #676). */
int j_setp(sh *s, char *nm, char **pk, int np, const char *val, int force)
{
	vec *ks = vb_get(s);
	char *ke, *br = bi_keys(s, nm, s->amask ? s->amask[2] : 0, ks, &ke);
	ent *e;
	var *v;
	int i;

	if (!br) {
		lg(HIBR_LERR, "json set: `%s': not a valid name", nm);
		vb_put(s, ks);
		return 2;
	}
	for (i = 0; i < np; i++)
		v_add(ks, pk[i]);
	v_setp(s, nm, (char **)ks->p, (int)ks->n, val);
	e = v_path(s, nm, (char **)ks->p, (int)ks->n, 0);
	if (e)
		e->ty = force ? J_STR : j_guess(val);
	if ((v = v_find(s, nm)))
		v->am = 1;
	lg(HIBR_LDBG, "json set into %s at depth %d", nm, (int)ks->n);
	bi_unkeys(br, ke);
	vb_put(s, ks);
	return e ? HIBR_OK : HIBR_FAIL;
}

/* Parse, query, edit and print JSON documents. */
int b_json(sh *s, int ac, char **av)
{
	struct jp j;
	var *v;
	ent *e, root;
	char **ks, **pk = 0, *tn;
	int nk, np = 0, pretty = 0, i = 2, force = 0;
	char *txt;
	str o;
	const char *sub = ac > 1 ? av[1] : "";

	if (ac < 3) {
		lg(HIBR_LERR, "usage: json parse|get|set|emit|keys|len|type var ...");
		return 2;
	}
	if (!strcmp(sub, "parse")) {
		txt = ac > 3 ? xs(av[3]) : slurp(stdin);
		memset(&root, 0, sizeof root);
		j.p = txt;
		j.bad = 0;
		j.dep = 0;
		j_val(&j, &root);
		j_ws(&j);
		if (!j.bad && *j.p) {
			lg(HIBR_LDBG, "json: text after the document");
			j.bad = 1;
		}
		if (j.bad) {
			lg(HIBR_LERR, "json: malformed input near '%.16s'", j.p);
			mp_free(root.map);
			free(root.s);
			free(txt);
			return HIBR_FAIL;
		}
		if (strchr(av[2], '[') && j_parsep(s, av[2], &root)) {
			free(txt);
			return HIBR_OK;
		}
		if (hibr_set(s, av[2], root.s ? root.s : "", 0) != HIBR_OK) {
			mp_free(root.map);
			free(root.s);
			free(txt);
			return HIBR_FAIL;
		}
		v = v_find(s, av[2]);
		if (v && (v->at & A_WATCH) && (root.map || root.ty == J_ARR || root.ty == J_OBJ) &&
		    v_watchask(s, av[2], 0, 0)) {
			mp_free(root.map);
			free(root.s);
			free(txt);
			return HIBR_FAIL;
		}
		if (v) {
			v_free_el(v);
			v->map = root.map;
			v->n = root.n;
			v->ty = root.ty;
			v->am = root.map || root.ty == J_ARR || root.ty == J_OBJ;
		} else {
			mp_free(root.map);
		}
		free(root.s);
		free(txt);
		lg(HIBR_LDBG, "json parsed into %s", av[2]);
		return HIBR_OK;
	}
	tn = av[2];
	if (strcmp(sub, "set") && strchr(av[2], '[')) {
		vec *kv = vb_get(s);
		char *ke, *br;

		tn = ar_dup(s->xa, av[2], strlen(av[2]));
		br = bi_keys(s, tn, s->amask ? s->amask[2] : 0, kv, &ke);
		if (!br) {
			lg(HIBR_LERR, "json %s: `%s': not a valid name", sub, av[2]);
			vb_put(s, kv);
			return 2;
		}
		np = (int)kv->n;
		pk = ar_alloc(s->xa, ((size_t)np + 1) * sizeof *pk);
		memcpy(pk, kv->p, (size_t)np * sizeof *pk);
		vb_put(s, kv);
		lg(HIBR_LDBG, "json %s reads %s from %d keys in, as a path would", sub, tn, np);
	}
	v = v_find(s, tn);
	if (!strcmp(sub, "emit")) {
		for (; i < ac; i++)
			if (!strcmp(av[i], "-p"))
				pretty = 1;
		e = v && np ? v_path(s, tn, pk, np, 0) : 0;
		if (!v || (np && !e)) {
			lg(HIBR_LERR, "json: %s is not set", av[2]);
			return HIBR_FAIL;
		}
		s_init(&o);
		if (e)
			j_out(&o, e->map, e->n, e->s, e->ty, pretty, 0);
		else
			j_out(&o, v->map, v->n, v->v, !v->map && v->am && !v->ty ?
			      ((v->at & A_ASSOC) ? J_OBJ : J_ARR) : v->ty, pretty, 0);
		if (!s->bind)
			printf("%s\n", o.p ? o.p : "null");
		hibr_set(s, "RET", o.p ? o.p : "null", 0);
		s_free(&o);
		return HIBR_OK;
	}
	if (ac < 4) {
		lg(HIBR_LERR, "json %s: a path is required", sub);
		return 2;
	}
	nk = j_path(s, av[3], &ks);
	if (np) {
		char **kk = ar_alloc(s->xa, ((size_t)np + (size_t)nk + 1) * sizeof *kk);

		memcpy(kk, pk, (size_t)np * sizeof *kk);
		memcpy(kk + np, ks, (size_t)nk * sizeof *kk);
		ks = kk;
		nk += np;
	}
	if (!strcmp(sub, "set")) {
		if (ac < 5) {
			lg(HIBR_LERR, "json set: a value is required");
			return 2;
		}
		for (i = 5; i < ac; i++)
			if (!strcmp(av[i], "-s"))
				force = 1;
		if (strchr(av[2], '['))
			return j_setp(s, av[2], ks, nk, av[4], force);
		v_setp(s, av[2], ks, nk, av[4]);
		e = v_path(s, av[2], ks, nk, 0);
		if (e)
			e->ty = force ? J_STR : j_guess(av[4]);
		return HIBR_OK;
	}
	if (!v) {
		lg(HIBR_LERR, "json: %s is not set", av[2]);
		return HIBR_FAIL;
	}
	e = nk ? v_path(s, tn, ks, nk, 0) : 0;
	if (nk && !e)
		return HIBR_FAIL;
	if (!strcmp(sub, "get")) {
		const char *sc = e ? e->s : v->v;
		ent *m = e ? e->map : v->map;
		size_t n = e ? e->n : v->n;
		short ty = e ? e->ty : v->ty;
		s_init(&o);
		if (m || ty == J_ARR || ty == J_OBJ)
			j_out(&o, m, n, sc, ty, 0, 0);
		else
			s_cat(&o, sc ? sc : "");
		if (ac > 4 && av[4][0] != '-')
			hibr_set(s, av[4], o.p ? o.p : "", 0);
		else if (!s->bind)
			printf("%s\n", o.p ? o.p : "");
		hibr_set(s, "RET", o.p ? o.p : "", 0);
		s_free(&o);
		return HIBR_OK;
	}
	if (!strcmp(sub, "keys")) {
		ent *m = e ? e->map : v->map;
		s_init(&o);
		for (; m; m = m->nx) {
			if (o.n)
				s_ch(&o, ' ');
			s_cat(&o, m->k);
		}
		if (ac > 4)
			hibr_set(s, av[4], o.p ? o.p : "", 0);
		else if (!s->bind)
			printf("%s\n", o.p ? o.p : "");
		hibr_set(s, "RET", o.p ? o.p : "", 0);
		s_free(&o);
		return HIBR_OK;
	}
	if (!strcmp(sub, "len")) {
		s_init(&o);
		s_num(&o, (long)(e ? e->n : v->n));
		if (!s->bind)
			printf("%s\n", o.p ? o.p : "0");
		hibr_set(s, "RET", o.p ? o.p : "0", 0);
		s_free(&o);
		return HIBR_OK;
	}
	if (!strcmp(sub, "type")) {
		const char *tn = e ? j_tname(e->ty, e->map)
				   : j_tname(v->ty, v->map);

		if (!s->bind)
			printf("%s\n", tn);
		hibr_set(s, "RET", tn, 0);
		return HIBR_OK;
	}
	lg(HIBR_LERR, "json: %s: unknown subcommand", sub);
	return 2;
}
