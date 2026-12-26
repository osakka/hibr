#include "pri.h"
#include <ctype.h>
#include <pwd.h>
#include <dirent.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
#include <errno.h>
#include <limits.h>

#ifdef HIBR_CENSUS
#define XV(s, p, b, m, t, n) xputv(s, p, b, m, t, n)
static int ce_xfl;
#else
#define XV(s, p, b, m, t, n) xput(b, m, t, n, (p)->q || (s)->strict)
#endif

void xvar2(sh *s, part *p, str *b, str *m, const char *v);
char *xop1(sh *s, part *p, const char *v);
int xucheck(int op);
char *xrepw(sh *s, part *p, char **mk);
void xunset(sh *s, const char *nm);

/* Render a signed number into the expansion arena. */
char *xnum(sh *s, long v)
{
	unsigned long u = v < 0 ? -(unsigned long)v : (unsigned long)v;
	unsigned long t = u;
	size_t d = 1, off = v < 0 ? 1 : 0;
	char *p;

	while (t >= 10) {
		t /= 10;
		d++;
	}
	p = ar_alloc(s->xa, d + off + 1);
	p[d + off] = 0;
	while (d--) {
		p[off + d] = (char)('0' + (u % 10));
		u /= 10;
	}
	if (v < 0)
		p[0] = '-';
	return p;
}

/* Join the positional parameters with a separator. */
char *xjoin(sh *s, const char *sep)
{
	str b;
	int i;
	char *r;

	s_init(&b);
	for (i = 0; i < s->ac; i++) {
		if (i)
			s_cat(&b, sep);
		s_cat(&b, s->av[i]);
	}
	r = ar_dup(s->xa, b.p ? b.p : "", b.n);
	s_free(&b);
	return r;
}

/* What $* and ${a[*]} join with: IFS's first character, a space when IFS
   is unset, and nothing when it is empty and the expansion is quoted. */
const char *xsep(sh *s, int q)
{
	const char *f = sh_ifs(s);
	size_t n = 1;

	if (!f)
		return " ";
	if (!*f)
		return q ? "" : " ";
	if ((unsigned char)*f >= 0xc0)
		while (n < 4 && ((unsigned char)f[n] & 0xc0) == 0x80)
			n++;
	return ar_dup(s->xa, f, n);
}

/* Whether a subscript list ends in [*] rather than [@]. */
int xstar(char **ks, int nk)
{
	return ks && ks[nk] && ks[nk][0] == '*';
}

/* Resolve a parameter name to its value or NULL. */
const char *xval(sh *s, const char *k)
{
	if (k[0] && !k[1]) {
		switch (k[0]) {
		case '?':
			return xnum(s, s->st);
		case '#':
			return xnum(s, s->ac);
		case '$':
			return xnum(s, s->pid);
		case '0':
			return s->arg0 ? s->arg0 : "hibr";
		case '*':
			return xjoin(s, xsep(s, 0));
		case '@':
			return xjoin(s, " ");
		case '-':
			return sh_dash(s);
		}
		if (isdigit((unsigned char)k[0])) {
			int i = k[0] - '0';
			return i >= 1 && i <= s->ac ? s->av[i - 1] : 0;
		}
	} else if (isdigit((unsigned char)k[0])) {
		const char *e = k;
		long i = 0;

		while (isdigit((unsigned char)*e) && i <= s->ac)
			i = i * 10 + (*e++ - '0');
		if (!*e || isdigit((unsigned char)*e))
			return i >= 1 && i <= s->ac ? s->av[i - 1] : 0;
	}
	{
		const char *r = hibr_get(s, k);
		if (r)
			return r;
	}
	if (!strcmp(k, "RANDOM"))
		return xnum(s, (long)(rand() % 32768));
	if (k[0] == 'B' && !strcmp(k, "BASH_SOURCE"))
		return s->src ? s->src : "";
	if (k[0] == 'L' && !strcmp(k, "LINENO"))
		return xnum(s, (long)s->ln);
	if (!strcmp(k, "SECONDS"))
		return xnum(s, (long)time(0) - s->t0);
	if (k[0] == 'E' && !strncmp(k, "EPOCH", 5)) {
		if (!strcmp(k + 5, "REALTIME"))
			return xclock(s);
		if (!strcmp(k + 5, "SECONDS"))
			return xnum(s, (long)time(0));
	}
	return 0;
}

/* Render the wall clock as bash's EPOCHREALTIME does: seconds, a point, and
   six digits of microseconds. */
char *xclock(sh *s)
{
	struct timespec ts;
	char *sec, *p;
	size_t n;
	long us;
	int i;

	clock_gettime(CLOCK_REALTIME, &ts);
	sec = xnum(s, (long)ts.tv_sec);
	n = strlen(sec);
	p = ar_alloc(s->xa, n + 8);
	memcpy(p, sec, n);
	p[n] = '.';
	us = ts.tv_nsec / 1000;
	for (i = 6; i >= 1; i--) {
		p[n + i] = (char)('0' + us % 10);
		us /= 10;
	}
	p[n + 7] = 0;
	return p;
}

/* List the positional parameters for slicing, element zero being $0. */
void xposlist(sh *s, vec *lst)
{
	int i;

	v_add(lst, (void *)(s->arg0 ? s->arg0 : "hibr"));
	for (i = 0; i < s->ac; i++)
		v_add(lst, (void *)s->av[i]);
}

/* Count characters rather than bytes, so ${#s} reports what the eye sees. */
size_t u8n(const char *t, size_t n)
{
	size_t i, c = 0;

	for (i = 0; i < n; i++)
		if (((unsigned char)t[i] & 0xC0) != 0x80)
			c++;
	return c;
}

/* The byte offset at which the cth character starts, clamped to the end. */
size_t u8off(const char *t, size_t n, size_t c)
{
	size_t i = 0;

	while (c-- && i < n) {
		i++;
		while (i < n && ((unsigned char)t[i] & 0xC0) == 0x80)
			i++;
	}
	return i > n ? n : i;
}

/* Resolve an offset and length against a list, clamped to its bounds. */
void xslice(sh *s, part *p, size_t n, long *off, long *len)
{
	char *spec = xone(s, p->arg), *colon = strchr(spec, ':');

	if (colon)
		*colon = 0;
	*off = ax_run(s, spec);
	if (*off < 0)
		*off += (long)n;
	if (*off < 0)
		*off = 0;
	if (*off > (long)n)
		*off = (long)n;
	*len = colon ? ax_run(s, colon + 1) : (long)n - *off;
	if (*len < 0)
		*len = (long)n - *off + *len;
	if (*len < 0)
		*len = 0;
	if (*off + *len > (long)n)
		*len = (long)n - *off;
}

/* ${a[@]:off:len} of an indexed array, as bash counts it: off is an index,
   not a position, so the slice keeps the elements whose index is at least
   off -- counted from the highest index plus one when off is negative --
   in the order the array lists them, and len counts those (Gitea #442).
   keys are the indexes of lst's elements; lst is narrowed in place. A map
   with a key that is not an index answers -1 before anything is expanded,
   and is sliced by position. */
int xslicek(sh *s, part *p, vec *keys, vec *lst, long *len)
{
	char *spec, *colon;
	long off, top = 0, n = (long)keys->n, i, j = 0, k;
	const char *c;

	for (i = 0; i < n; i++) {
		c = (char *)keys->p[i];
		if (!*c)
			return -1;
		for (; *c; c++)
			if (!isdigit((unsigned char)*c))
				return -1;
		k = atol((char *)keys->p[i]);
		if (k + 1 > top)
			top = k + 1;
	}
	spec = xone(s, p->arg);
	colon = strchr(spec, ':');
	if (colon)
		*colon = 0;
	off = ax_run(s, spec);
	if (off < 0)
		off += top;
	if (off >= 0)
		for (i = 0; i < n; i++)
			if (atol((char *)keys->p[i]) >= off)
				lst->p[j++] = lst->p[i];
	lst->n = (size_t)j;
	*len = colon ? ax_run(s, colon + 1) : j;
	if (*len < 0)
		*len = j + *len;
	if (*len < 0)
		*len = 0;
	if (*len > j)
		*len = j;
	return 0;
}

/* An array's elements for ${a[@]:off:len} into lst, and where the slice
   starts and how long it is: an indexed array is sliced by its keys, an
   associative one by position. */
void xaslice(sh *s, part *p, char **ks, int nk, vec *lst, long *off, long *len)
{
	v_list(s, p->t, ks, nk, lst, 0);
	*off = -1;
	if (!xassoc(s, p->t) && nk <= 1) {
		vec *kl = vb_get(s);

		v_list(s, p->t, ks, nk, kl, 1);
		if (!xslicek(s, p, kl, lst, len))
			*off = 0;
		vb_put(s, kl);
	}
	if (*off < 0)
		xslice(s, p, lst->n, off, len);
}

/* One element's value; a scalar, or the one a nameref reaches, is its own
   element 0, as in bash -- and a negative subscript on one is bash's
   error, which xneg left unresolved for want of an array to count in. */
const char *xgetk(sh *s, const char *nm, char **ks, int nk)
{
	const char *v = v_getp(s, nm, ks, nk);
	var *sv;
	int neg;

	if (!v && nk == 1 &&
	    ((neg = ks[0][0] == '-' && isdigit((unsigned char)ks[0][1])) ||
	     (ks[0][0] == '0' && !ks[0][1]))) {
		sv = v_find(s, nm);
		if (sv && (sv->at & A_REF)) {
			sv = v_findr(s, &nm);
			if (sv && (sv->at & A_REF)) {
				lg(HIBR_LTRC, "%s[0]: the reference reaches no scalar", nm);
				return 0;
			}
		}
		if (sv && sv->v && !sv->map && !sv->am) {
			if (neg) {
				lg(HIBR_LERR, "%s: bad array subscript", nm);
				return 0;
			}
			v = sv->v;
		}
	}
	return v;
}

/* A subscripted value, or empty for an entry that holds a map, which is set though it has no scalar; one walk, and xgetk's own rules only for key 0 and a negative key. */
const char *xgetset(sh *s, const char *nm, char **ks, int nk)
{
	ent *e;

	if (!nk)
		return xgetk(s, nm, ks, nk);
	e = v_path(s, nm, ks, nk, 0);
	if (e && e->s)
		return e->s;
	if (e && (e->map || e->ty == J_OBJ || e->ty == J_ARR)) {
		lg(HIBR_LTRC, "%s[...] holds a map: it is set, and empty as a value", nm);
		return "";
	}
	if (nk == 1 && ((ks[0][0] == '0' && !ks[0][1]) ||
			(ks[0][0] == '-' && isdigit((unsigned char)ks[0][1]))))
		return xgetk(s, nm, ks, nk);
	return 0;
}

/* Append text to the buffer with a uniform quoting mask. */
void xput(str *b, str *m, const char *t, size_t n, int q)
{
	if (!n)
		return;
	s_add(b, t, n);
	s_grow(m, n);
	memset(m->p + m->n, q ? 1 : 0, n);
	m->n += n;
	m->p[m->n] = 0;
}

#ifdef HIBR_CENSUS
/* Add an expansion's value, logging one strict expansion would keep from globbing. */
void xputv(sh *s, part *p, str *b, str *m, const char *t, size_t n)
{
	size_t i;

	if (!p->q && !s->strict &&
	    (!(ce_xfl & HIBR_XONE) || (ce_xfl & HIBR_XPAT)))
		for (i = 0; i < n; i++)
			if (strchr("*?[\\", t[i])) {
				ce_exp(s, "glob", t, n);
				break;
			}
	xput(b, m, t, n, p->q || s->strict);
}
#endif

/* Expand a word to one field, as a scalar assignment or a pattern (fl:
   HIBR_XONE or HIBR_XPAT, which keeps quoted characters literal). */
char *xonef(sh *s, word *w, int fl)
{
	vec *o;
	char *r;

	if (!w)
		return ar_dup(s->xa, "", 0);
	o = vb_get(s);
	xw(s, w, o, fl);
	r = o->n ? (char *)o->p[0] : ar_dup(s->xa, "", 0);
	vb_put(s, o);
	return r;
}

/* Expand a word into a single joined string. */
char *xone(sh *s, word *w)
{
	return xonef(s, w, HIBR_XONE);
}

/* Expand a word into a match pattern, keeping quoted characters literal. */
char *xpat(sh *s, word *w)
{
	return xonef(s, w, HIBR_XPAT);
}

/* The number of characters a pattern always matches, or -1 when it can
   match more than one length -- or is an unclosed bracket, which matches
   nothing, so that a caller falls back to trying every end. */
long glen(const char *p)
{
	long n = 0;
	const char *q;
	unsigned cp;

	while (*p) {
		if (*p == '*' || (p[1] == '(' && (*p == '?' || *p == '+' ||
						  *p == '@' || *p == '!')))
			return -1;
		if (*p == '[') {
			gbrk(p, 0, &q);
			p = q ? q + 1 : p + 1;
		} else {
			if (*p == '\\' && p[1])
				p++;
			p += gch(p, &cp);
		}
		n++;
	}
	return n;
}

/* The byte k characters on from byte i of w, n bytes long, or (size_t)-1
   when the text ends first. */
size_t gfw(const char *w, size_t n, size_t i, long k)
{
	unsigned cp;

	for (; k > 0; k--) {
		if (i >= n)
			return (size_t)-1;
		i += (size_t)gch(w + i, &cp);
	}
	return i <= n ? i : (size_t)-1;
}

/* How many bytes the last k characters of w, n bytes long, take, or
   (size_t)-1 when it has fewer. */
size_t gbk(const char *w, size_t n, long k)
{
	size_t i = n;

	for (; k > 0; k--) {
		if (!i)
			return (size_t)-1;
		do
			i--;
		while (i > 0 && ((unsigned char)w[i] & 0xC0) == 0x80);
	}
	return n - i;
}

/* Whether byte i of w, n bytes long, begins a character: the end does,
   and so does anything but a UTF-8 continuation byte. */
int gat(const char *w, size_t n, size_t i)
{
	return i >= n || ((unsigned char)w[i] & 0xC0) != 0x80;
}

/* The byte a pattern's first element must be, or -1 when it may be any. */
int gfirst(const char *p)
{
	if (!*p || *p == '*' || *p == '?' || *p == '[' ||
	    (p[1] == '(' && (*p == '+' || *p == '@' || *p == '!')))
		return -1;
	if (*p == '\\' && p[1])
		p++;
	return (unsigned char)*p;
}

/* Whether a directory entry is a folder of its own, not a link to one: the entry's own type where the system gives it, and lstat only where it does not, so ** costs no system call per file (Gitea #444). */
int gisdir(struct dirent *de, const char *path, struct stat *st)
{
#ifdef DT_DIR
	if (de->d_type == DT_DIR)
		return 1;
	if (de->d_type != DT_UNKNOWN)
		return 0;
#endif
	return !lstat(path, st) && S_ISDIR(st->st_mode);
}

/* The literal byte a pattern must end with, or -1 when its last element is a wildcard, a bracket, an extended group or a lone backslash: a prefix not ending in that byte cannot match, which spares a basename trim a match per position (Gitea #444). */
int glast(const char *p)
{
	size_t n = strlen(p), k = 0;
	int c;

	if (!n)
		return -1;
	c = (unsigned char)p[n - 1];
	while (k + 1 < n && p[n - 2 - k] == '\\')
		k++;
	if (k & 1)
		return c;
	if (c == '*' || c == '?' || c == ']' || c == ')' || c == '\\')
		return -1;
	return c;
}

/* The pattern with a star before it, after it or both, which says whether
   any part of a text could match at all; 0 where adding one would change
   what the pattern means -- a leading ( would become *( and a trailing
   lone backslash would escape the star. */
const char *gwrap(sh *s, const char *pat, int pre, int post)
{
	size_t n = strlen(pat), k = 0;
	str b;
	char *r;

	if (pre && *pat == '(')
		return 0;
	while (k < n && pat[n - 1 - k] == '\\')
		k++;
	if (post && (k & 1))
		return 0;
	s_init(&b);
	if (pre)
		s_ch(&b, '*');
	s_cat(&b, pat);
	if (post)
		s_ch(&b, '*');
	r = ar_dup(s->xa, b.p, b.n);
	s_free(&b);
	return r;
}

/* Match a pattern against bytes a to b of a writable text, in place. */
int gcut(const char *pat, char *w, size_t a, size_t b)
{
	char c = w[b];
	int ok;

	w[b] = 0;
	ok = gmatch(pat, w + a);
	w[b] = c;
	return ok;
}

/* Whether every byte of w a character walk lands on begins a character: text with a stray continuation byte steps differently forwards and backwards. */
int gsound(const char *w, size_t n)
{
	size_t i;
	unsigned cp;

	for (i = 0; i < n; i += (size_t)gch(w + i, &cp))
		if (!gat(w, n, i))
			return 0;
	return 1;
}

/* The end of the shortest or longest prefix of w that a pattern matches when it is a star and then something of one length, in one pass over the text where trying each end searched it again for every one -- which a text under HIBR_TRIMN bytes does sooner: 1 with the end in e, 0 when none does, -1 when the pattern or the text is not of that kind. */
int gtail(const char *pat, char *w, size_t n, int lng, size_t *e)
{
	size_t a, b;
	long len;
	int c0;

	if (n < HIBR_TRIMN || *pat != '*' || pat[1] == '(')
		return -1;
	while (*pat == '*' && pat[1] != '(')
		pat++;
	if (*pat == '(' || (len = glen(pat)) < 0 || !gsound(w, n))
		return -1;
	if (!lng)
		return xfind(w, n, 0, pat, len, 0, &a, e);
	if ((a = gbk(w, n, len)) == (size_t)-1)
		return 0;
	a = n - a;
	b = n;
	c0 = gfirst(pat);
	while ((c0 >= 0 && (unsigned char)w[a] != c0) || !gcut(pat, w, a, b)) {
		if (!a)
			return 0;
		do
			a--;
		while (!gat(w, n, a));
		do
			b--;
		while (!gat(w, n, b));
	}
	*e = b;
	return 1;
}

/* Find the leftmost longest match of a pattern in w at or after byte i,
   into ms and me: len is glen's answer, any the starred pattern that says
   whether one is left at all (or 0), and w is writable so that each end
   is tried in place rather than copied out. */
int xfind(char *w, size_t n, size_t i, const char *pat, long len,
	  const char *any, size_t *ms, size_t *me)
{
	int c0 = gfirst(pat), got;
	size_t p, e;
	char *q;
	unsigned cp;

	if (len < 0 && (got = gtail(pat, w + i, n - i, 1, &e)) >= 0) {
		*ms = i;
		*me = i + e;
		return got;
	}
	if (any && !gmatch(any, w + i))
		return 0;
	for (p = i; p <= n; p = p < n ? p + (size_t)gch(w + p, &cp) : n + 1) {
		if (c0 >= 0) {
			if (p >= n || !(q = memchr(w + p, c0, n - p)))
				return 0;
			p = (size_t)(q - w);
		}
		if (len >= 0) {
			e = gfw(w, n, p, len);
			if (e == (size_t)-1)
				return 0;
			if (!gcut(pat, w, p, e))
				continue;
		} else {
			got = 0;
			for (e = n + 1; e-- > p;)
				if (gat(w, n, e) && (got = gcut(pat, w, p, e)))
					break;
			if (!got)
				continue;
		}
		*ms = p;
		*me = e;
		return 1;
	}
	return 0;
}

/* Strip the shortest or longest matching prefix or suffix from a value:
   a pattern of one length has one candidate, and none is tried when the
   starred pattern says no prefix (or suffix) can match. */
char *xtrim(sh *s, const char *v, const char *pat, int op)
{
	size_t n = strlen(v), i = 0, k;
	long len = glen(pat);
	int pre = op == V_RS || op == V_RL, lng = op == V_RL || op == V_SL;
	int got = 0, lit;
	const char *any;
	str w;
	char *r;

	if (!n || (len >= 0 && (size_t)len > n))
		return ar_dup(s->xa, v, n);
	if (pre && len < 0 && n >= HIBR_TRIMN && *pat == '*') {
		r = ar_dup(s->xa, v, n);
		if ((got = gtail(pat, r, n, lng, &i)) >= 0)
			return got ? r + i : r;
		got = 0;
	}
	any = len < 0 ? gwrap(s, pat, !pre, pre) : 0;
	if (any && !gmatch(any, v))
		return ar_dup(s->xa, v, n);
	lit = len < 0 ? (pre ? glast(pat) : gfirst(pat)) : -1;
	s_init(&w);
	if (pre)
		s_add(&w, v, n);
	for (k = 0; k <= n; k++) {
		if (len >= 0)
			i = pre ? gfw(v, n, 0, len) : gbk(v, n, len);
		else
			i = lng ? n - k : k;
		if (i == (size_t)-1)
			break;
		if (lit >= 0 && (!i || (unsigned char)(pre ? v[i - 1] : v[n - i]) != lit))
			continue;
		if (len < 0 && !gat(v, n, pre ? i : n - i))
			continue;
		if (pre ? gcut(pat, w.p, 0, i) : gmatch(pat, v + n - i)) {
			got = 1;
			break;
		}
		if (len >= 0)
			break;
	}
	s_free(&w);
	if (!got)
		i = 0;
	r = pre ? ar_dup(s->xa, v + i, n - i) : ar_dup(s->xa, v, n - i);
	return r;
}

/* Add a replacement to out: with mk, an unquoted & in it stands for the
   text matched, m for mn bytes, as bash 5.2's patsub_replacement has it;
   without, it is added as written. */
void xrepcat(str *out, const char *rep, const char *mk, const char *m, size_t mn)
{
	size_t i;

	if (!mk) {
		s_cat(out, rep);
		return;
	}
	for (i = 0; rep[i]; i++)
		if (rep[i] == '&' && !mk[i])
			s_add(out, m, mn);
		else if (rep[i] == '\\' && !mk[i] && rep[i + 1] == '&')
			s_ch(out, rep[++i]);
		else
			s_ch(out, rep[i]);
}

/* Replace the first or every match of a pattern inside a value, as bash
   does: the leftmost longest each time, an empty match taking the whole
   character after it along, and an empty pattern matching nothing. */
char *xrepl(sh *s, const char *v, const char *pat, const char *rep,
	    const char *mk, int all)
{
	size_t n = strlen(v), i = 0, ms, me;
	long len;
	const char *any;
	str w, out;
	char *r;

	if (!*pat)
		return ar_dup(s->xa, v, n);
	if (!n && !gmatch(pat, ""))
		return ar_dup(s->xa, "", 0);
	s_init(&out);
	if (!n) {
		xrepcat(&out, rep, mk, "", 0);
		r = ar_dup(s->xa, out.p ? out.p : "", out.n);
		s_free(&out);
		return r;
	}
	len = glen(pat);
	any = len < 0 ? gwrap(s, pat, 1, 1) : 0;
	s_init(&w);
	s_add(&w, v, n);
	while (i < n && xfind(w.p, n, i, pat, len, any, &ms, &me)) {
		s_add(&out, v + i, ms - i);
		xrepcat(&out, rep, mk, v + ms, me - ms);
		i = me;
		if (me == ms && i < n) {
			s_ch(&out, v[i++]);
			while (i < n && ((unsigned char)v[i] & 0xc0) == 0x80)
				s_ch(&out, v[i++]);
		}
		if (!all)
			break;
	}
	s_add(&out, v + i, n - i);
	r = ar_dup(s->xa, out.p ? out.p : "", out.n);
	s_free(&out);
	s_free(&w);
	return r;
}

/* Replace a match anchored at one end of the value, longest first. */
char *xrepl_a(sh *s, const char *v, const char *pat, const char *rep,
	      const char *mk, int end)
{
	size_t n = strlen(v), i = 0, k;
	long len = glen(pat);
	int got = 0;
	const char *any;
	str w, out;
	char *r;

	if (!n) {
		if (!gmatch(pat, ""))
			return ar_dup(s->xa, "", 0);
		s_init(&out);
		xrepcat(&out, rep, mk, "", 0);
		r = ar_dup(s->xa, out.p ? out.p : "", out.n);
		s_free(&out);
		return r;
	}
	if (len >= 0 && (size_t)len > n)
		return ar_dup(s->xa, v, n);
	s_init(&w);
	s_init(&out);
	s_add(&w, v, n);
	got = !end && len < 0 ? gtail(pat, w.p, n, 1, &i) : -1;
	any = got < 0 && len < 0 ? gwrap(s, pat, end, !end) : 0;
	if (!got || (any && !gmatch(any, v))) {
		s_free(&w);
		return ar_dup(s->xa, v, n);
	}
	got = got > 0;
	for (k = got ? n + 1 : 0; k <= n; k++) {
		if (len >= 0)
			i = end ? gbk(v, n, len) : gfw(v, n, 0, len);
		else
			i = n - k;
		if (i == (size_t)-1)
			break;
		if (len < 0 && !gat(v, n, end ? n - i : i))
			continue;
		if (end ? gmatch(pat, v + n - i) : gcut(pat, w.p, 0, i)) {
			got = 1;
			break;
		}
		if (len >= 0)
			break;
	}
	if (!got)
		s_add(&out, v, n);
	else if (end) {
		s_add(&out, v, n - i);
		xrepcat(&out, rep, mk, v + n - i, i);
	} else {
		xrepcat(&out, rep, mk, v, i);
		s_add(&out, v + i, n - i);
	}
	r = ar_dup(s->xa, out.p ? out.p : "", out.n);
	s_free(&out);
	s_free(&w);
	return r;
}

/* True when a subscript selects every element. */
int xall(const char *i)
{
	return i && (!strcmp(i, "@") || !strcmp(i, "*"));
}

/* Whether a subscript was *written* as a bare @ or *, which is the only
   thing that makes it the all-form. Written in quotes it is the key of
   that name, and merely *expanding* to one is not it either: `m[$i]` with
   i=* reads the entry named `*` in bash, where hibr answered the whole map
   joined until 0.99.118. So this asks the word rather than its value --
   one unquoted run of text that is exactly `@` or `*`. Gitea #148. */
int xallw(word *w)
{
	part *p;

	if (!w || !(p = w->p) || p->nx || p->k != P_TXT || p->q)
		return 0;
	return p->n == 1 && (p->t[0] == '@' || p->t[0] == '*');
}

/* Whether p's last subscript is written as a bare @, the form that makes a
   field of each element: asked of the word, so nothing is expanded, or
   evaluated twice, to find out (Gitea #439). */
int xlastat(part *p)
{
	word *lw = p->idx;

	while (lw && lw->nx)
		lw = lw->nx;
	return xallw(lw) && lw->p->t[0] == '@';
}

/* Whether a variable was declared with declare -A, whose subscripts are
   always literal keys, as in bash. */
int xassoc(sh *s, const char *nm)
{
	var *v = nm ? v_find(s, nm) : 0;

	return v && (v->at & A_ASSOC);
}

/* Resolve a subscript of the variable nm: numeric keys and expressions
   evaluate, names stay, and every key of a declare -A variable is literal. */
char *xkey(sh *s, const char *nm, char *t)
{
	const char *v, *c;
	size_t i;
	int digits = 1;

	if (!t || !*t)
		return t;
	for (i = 0; t[i]; i++)
		if (!isdigit((unsigned char)t[i]))
			digits = 0;
	if (digits)
		return t;
	if (strpbrk(t, "+-*/%()<>=!&|^ ") || *t == '~' ||
	    ((c = strchr(t, '?')) && strchr(c, ':')))
		return xassoc(s, nm) ? t : xnum(s, ax_run(s, t));
	if (isname(t)) {
		v = hibr_get(s, t);
		if (v && *v) {
			for (i = 0; v[i]; i++)
				if (!isdigit((unsigned char)v[i]))
					return t;
			return xassoc(s, nm) ? t : ar_dup(s->xa, v, strlen(v));
		}
	}
	return t;
}

/* Resolve a negative subscript against the highest key at that level. */
char *xneg(sh *s, const char *nm, char **ks, int lvl)
{
	vec *l = vb_get(s);
	long top = -1, k, want = atol(ks[lvl]);
	size_t j;

	v_list(s, nm, ks, lvl, l, 1);
	for (j = 0; j < l->n; j++) {
		k = atol((char *)l->p[j]);
		if (k > top)
			top = k;
	}
	vb_put(s, l);
	k = top + 1 + want;
	lg(HIBR_LTRC, "subscript %ld counts back to %ld", want, k);
	return k < 0 ? ks[lvl] : xnum(s, k);
}

/* Expand a part's subscript chain, dropping a trailing subscript that was
   *written* as a bare @ or *. Anything else is a key: `m["*"]` is the
   entry named `*` and so is `m[$i]` with i=*, where `m[*]` is every entry
   joined -- the same rule that makes `h["content-type"]` a literal key
   rather than arithmetic, and what bash does.

   Deciding on the subscript's expanded text instead, which this did until
   0.99.118, made an entry named `*` or `@` impossible to read back: the
   read answered the whole map joined and `${#m["*"]}` answered the count
   rather than the length. Only the assignment and `unset` were right,
   because those go through bi_keys, where the quote mask was already
   honoured -- which is the shape of this class of bug, one of two
   splitters taught a rule. Gitea #148. */
int xkeys(sh *s, part *p, char ***out, int *all)
{
	word *w, *last = 0;
	int n = 0, i = 0;
	char **ks;

	*all = 0;
	for (w = p->idx; w; w = w->nx)
		n++;
	ks = n ? ar_alloc(s->xa, (size_t)n * sizeof *ks) : 0;
	for (w = p->idx; w; w = w->nx) {
		ks[i] = xone(s, w);
		if (!xall(ks[i]) && !w_hasq(w)) {
			ks[i] = xkey(s, p->t, ks[i]);
			if (ks[i][0] == '-' && isdigit((unsigned char)ks[i][1]) &&
			    !xassoc(s, p->t))
				ks[i] = xneg(s, p->t, ks, i);
		}
		last = w;
		i++;
	}
	if (n && xallw(last)) {
		*all = 1;
		n--;
	}
	*out = ks;
	return n;
}

/* Join everything below a subscript path with a separator. */
char *xajoin(sh *s, const char *k, char **ks, int nk, const char *sep, int keys)
{
	vec *o = vb_get(s);
	str b;
	size_t i;
	char *r;

	v_list(s, k, ks, nk, o, keys);
	s_init(&b);
	for (i = 0; i < o->n; i++) {
		if (i)
			s_cat(&b, sep);
		s_cat(&b, (char *)o->p[i]);
	}
	r = ar_dup(s->xa, b.p ? b.p : "", b.n);
	s_free(&b);
	vb_put(s, o);
	return r;
}

/* A variable by name, through any nameref it is, or null: what bash's
   ${x@A} and ${x@a} report on. */
var *xvref(sh *s, const char *k)
{
	var *v = v_find(s, k);
	int hop = 0;

	while (v && (v->at & A_REF) && v->v && *v->v && hop++ < 16)
		v = v_find(s, v->v);
	return v;
}

/* Whether an operator acts on each element of ${a[@]} on its own, as bash's
   case changes, quoting, prompt expansion, pattern removal and substitution
   do (Gitea #440). */
int xper(int op)
{
	return op == V_XQ || op == V_XE || op == V_XP || op == V_XAT ||
	       op == V_UP || op == V_UPALL || op == V_LOW || op == V_LOWALL ||
	       op == V_RS || op == V_RL || op == V_SS || op == V_SL ||
	       op == V_SUB || op == V_SUBA || op == V_SUBP || op == V_SUBF;
}

unsigned x_brkn;
char **x_aks;
int x_ank;

/* A field break between two elements of an @ list: a space, so a context
   that joins reads it as one, marked 2 when quoted and 3 when not, so
   splitting ends a field there whatever IFS holds (Gitea #440). */
void xbrk(str *b, str *m, int q)
{
	s_ch(b, ' ');
	s_grow(m, 1);
	m->p[m->n++] = (char)(q ? 2 : 3);
	m->p[m->n] = 0;
	x_brkn++;
}

/* Whether "$@" or "$*" counts as set for -, = and ?, so that its value is
   the list itself rather than the operator's word. */
int xposok(sh *s, part *p)
{
	vec *lst = vb_get(s);
	int ok;

	xposlist(s, lst);
	ok = xlistok(s, p, lst, 1, p->t[0] == '*');
	vb_put(s, lst);
	return ok;
}

/* Whether a list from `from` on counts as set for -, = and ? : it has an
   element, and with a colon its join is not empty, as bash tests "$@". */
int xlistok(sh *s, part *p, vec *lst, size_t from, int star)
{
	const char *sep;
	size_t k;

	if (lst->n <= from)
		return 0;
	if (!p->col)
		return 1;
	for (k = from; k < lst->n; k++)
		if (*(char *)lst->p[k])
			return 1;
	sep = star ? xsep(s, p->q || s->strict) : " ";
	return lst->n - from > 1 && *sep;
}

/* Elements from..to of a list, joined: by IFS's first character for a *
   list, by field breaks for an @ list. */
void xlist(sh *s, part *p, str *b, str *m, vec *lst, size_t from, size_t to,
	   int star)
{
	const char *sep = star ? xsep(s, p->q || s->strict) : 0;
	size_t k;

	if (star && !p->q && !s->strict && sh_ifs(s) && !*sh_ifs(s)) {
		lg(HIBR_LTRC, "unquoted %s with an empty IFS keeps its fields",
		   p->t);
		star = 0;
	}
	for (k = from; k < to; k++) {
		const char *t = (char *)lst->p[k];

		if (k > from) {
			if (star)
				XV(s, p, b, m, sep, strlen(sep));
			else
				xbrk(b, m, p->q || s->strict);
		}
		XV(s, p, b, m, t, strlen(t));
	}
}

/* A copy of p with its pattern and replacement already expanded, so an
   operator applied to each element of a list runs a $( ) in them once
   rather than once an element. The pattern stays a pattern, its leading ~
   escaped so it is not expanded again; the replacement becomes quoted text. */
part xprep(sh *s, part *p)
{
	part q = *p;
	word *wp, *wr;
	part *tp, *tr;
	const char *pat, *r;
	str e;

	if (!p->arg)
		return q;
	pat = xpat(s, p->arg);
	s_init(&e);
	if (*pat == '~')
		s_ch(&e, '\\');
	s_cat(&e, pat);
	wp = ar_alloc(s->xa, sizeof *wp);
	tp = ar_alloc(s->xa, sizeof *tp);
	memset(wp, 0, sizeof *wp);
	memset(tp, 0, sizeof *tp);
	tp->k = P_TXT;
	tp->t = ar_dup(s->xa, e.p ? e.p : "", e.n);
	tp->n = e.n;
	wp->p = tp;
	s_free(&e);
	if (p->arg->nx) {
		char *rm;
		part **pt;
		size_t i = 0, j, rn;

		r = xrepw(s, p, &rm);
		rn = strlen(r);
		wr = ar_alloc(s->xa, sizeof *wr);
		memset(wr, 0, sizeof *wr);
		pt = &wr->p;
		while (i < rn || !wr->p) {
			int lit = !rm || rm[i] || r[i] == '~' || r[i] != '&';

			for (j = i; j < rn && (!rm || rm[j] || r[j] != '&') == lit; j++)
				;
			if (j == i && i < rn)
				j++;
			tr = ar_alloc(s->xa, sizeof *tr);
			memset(tr, 0, sizeof *tr);
			tr->k = P_TXT;
			tr->q = (unsigned)lit;
			tr->t = ar_dup(s->xa, r + i, j - i);
			tr->n = j - i;
			*pt = tr;
			pt = &tr->nx;
			i = j;
			if (!rn)
				break;
		}
		wp->nx = wr;
	}
	q.arg = wp;
	return q;
}

/* Each element of a list through an operator that acts on one at a time,
   then joined as xlist joins. */
void xlistop(sh *s, part *p, str *b, str *m, vec *lst, size_t from, int star)
{
	part q = xprep(s, p);
	size_t k;

	for (k = from; k < lst->n; k++)
		lst->p[k] = xop1(s, &q, (char *)lst->p[k]);
	xlist(s, p, b, m, lst, from, lst->n, star);
}

/* One value through an operator, as text: an element of ${a[@]}. */
char *xop1(sh *s, part *p, const char *v)
{
	str b2, m2;
	part q = *p;
	char *r;

	s_init(&b2);
	s_init(&m2);
	q.arr = 0;
	xvar2(s, &q, &b2, &m2, v);
	r = ar_dup(s->xa, b2.p ? b2.p : "", b2.n);
	s_free(&b2);
	s_free(&m2);
	return r;
}

/* ${a[@]@A}, ${a[@]@K} and ${a[@]@k}, and ${a[@]} through an operator that
   acts on each element, as one text: what bash's declare -p would say, the
   keys and values quoted as pairs, the keys and values joined, or each
   element changed and joined by sep. */
void xarrop(sh *s, part *p, const char *k, char **ks, int nk, str *o,
	    const char *sep)
{
	var *vr = xvref(s, k);
	vec *kl, *vl;
	size_t i;
	int assoc;

	if (!vr)
		return;
	if (p->op == V_XA) {
		b_decl1(s, vr, o, 0);
		while (o->n && o->p[o->n - 1] == '\n')
			o->p[--o->n] = 0;
		return;
	}
	kl = vb_get(s);
	vl = vb_get(s);
	v_list(s, k, ks, nk, kl, 1);
	v_list(s, k, ks, nk, vl, 0);
	assoc = (vr->at & A_ASSOC) != 0;
	for (i = 0; i < vl->n; i++) {
		const char *kk = i < kl->n ? (char *)kl->p[i] : "";

		if (p->op == V_XK) {
			if (i && !assoc)
				s_ch(o, ' ');
			b_qkey(s, o, kk, assoc);
			s_ch(o, ' ');
			b_qval(s, o, (char *)vl->p[i], 0);
			if (assoc)
				s_ch(o, ' ');
		} else if (p->op == V_XKW) {
			if (i)
				s_cat(o, sep);
			s_cat(o, kk);
			s_cat(o, sep);
			s_cat(o, (char *)vl->p[i]);
		} else {
			if (i)
				s_cat(o, sep);
			s_cat(o, xop1(s, p, (char *)vl->p[i]));
		}
	}
	vb_put(s, kl);
	vb_put(s, vl);
}

/* Expand one variable part into the output buffer; through an indirection, @A and @a describe the variable named, not the one naming it. */
void xvar(sh *s, part *p, str *b, str *m)
{
	const char *v;
	char *a;

	if (p->arr) {
		char **ks;
		int all, nk = xkeys(s, p, &ks, &all);
		if (p->op == V_LEN) {
			const char *lv = all ? 0 : xgetk(s, p->t, ks, nk);
			char *c = xnum(s, all ?
				       (long)v_count(s, p->t, ks, nk) :
				       (long)u8n(lv ? lv : "",
						 lv ? strlen(lv) : 0));
			xput(b, m, c, strlen(c), 1);
			return;
		}
		if (p->op == V_KEYS && all && !xstar(ks, nk)) {
			vec *kl = vb_get(s);
			v_list(s, p->t, ks, nk, kl, 1);
			xlist(s, p, b, m, kl, 0, kl->n, 0);
			vb_put(s, kl);
			return;
		}
		if (p->op == V_KEYS) {
			a = xajoin(s, p->t, ks, nk, xstar(ks, nk) ?
				   xsep(s, p->q || s->strict) : " ", 1);
			XV(s, p, b, m, a, strlen(a));
			return;
		}
		if (all && p->op == V_SUBSTR) {
			vec *lst = vb_get(s);
			long off, len;
			xaslice(s, p, ks, nk, lst, &off, &len);
			xlist(s, p, b, m, lst, (size_t)off, (size_t)(off + len),
			      xstar(ks, nk));
			vb_put(s, lst);
			return;
		}
		if (all && xper(p->op) && v_find(s, p->t)) {
			vec *lst = vb_get(s);
			v_list(s, p->t, ks, nk, lst, 0);
			xlistop(s, p, b, m, lst, 0, xstar(ks, nk));
			vb_put(s, lst);
			return;
		}
		if (all && v_find(s, p->t) && (p->op == V_NONE ||
		    p->op == V_DEF || p->op == V_ASG || p->op == V_ERR)) {
			vec *lst = vb_get(s);
			v_list(s, p->t, ks, nk, lst, 0);
			if (p->op == V_NONE ||
			    xlistok(s, p, lst, 0, xstar(ks, nk))) {
				xlist(s, p, b, m, lst, 0, lst->n,
				      xstar(ks, nk));
				vb_put(s, lst);
				return;
			}
			vb_put(s, lst);
		}
		if (all && (p->op == V_XA || p->op == V_XK ||
			    p->op == V_XKW || xper(p->op))) {
			str j;

			s_init(&j);
			xarrop(s, p, p->t, ks, nk, &j, xstar(ks, nk) ?
			       xsep(s, p->q || s->strict) : " ");
			XV(s, p, b, m, j.p ? j.p : "", j.n);
			s_free(&j);
			return;
		}
		if (all)
			v = v_find(s, p->t) ?
				xajoin(s, p->t, ks, nk, xstar(ks, nk) ?
				       xsep(s, p->q || s->strict) : " ", 0) : 0;
		else
			v = xgetset(s, p->t, ks, nk);
		if (!all && !v && s->uset && xucheck(p->op) &&
		    (v_find(s, p->t) || nk > 1 || strcmp(ks[0], "0"))) {
			str nm;
			int i;

			s_init(&nm);
			s_cat(&nm, p->t);
			for (i = 0; i < nk; i++) {
				s_ch(&nm, '[');
				s_cat(&nm, ks[i]);
				s_ch(&nm, ']');
			}
			xunset(s, nm.p);
			s_free(&nm);
			return;
		}
		if (!v && nk <= 1 && (all || !strcmp(ks[0], "0")) &&
		    !v_find(s, p->t)) {
			v = xval(s, p->t);
			if (v)
				lg(HIBR_LTRC, "%s is computed; its [0] is its value",
				   p->t);
		}
		if (!all && p->op == V_ASG) {
			x_aks = ks;
			x_ank = nk;
		}
	} else if (p->op == V_KEYS) {
		a = xajoin(s, p->t, 0, 0, " ", 1);
		XV(s, p, b, m, a, strlen(a));
		return;
	} else if (p->op == V_NAMES) {
		vec *nm = vb_get(s);
		str j;
		size_t i;
		v_names(s, p->t, nm);
		if (nm->n > 1)
			qsort(nm->p, nm->n, sizeof *nm->p, gcmp);
		if (!p->col) {
			for (i = 0; i < nm->n; i++) {
				char *t = (char *)nm->p[i];
				nm->p[i] = ar_dup(s->xa, t, strlen(t));
				free(t);
			}
			xlist(s, p, b, m, nm, 0, nm->n, 0);
			vb_put(s, nm);
			return;
		}
		s_init(&j);
		for (i = 0; i < nm->n; i++) {
			if (i)
				s_cat(&j, xsep(s, p->q || s->strict));
			s_cat(&j, (char *)nm->p[i]);
			free(nm->p[i]);
		}
		XV(s, p, b, m, j.p ? j.p : "", j.n);
		s_free(&j);
		vb_put(s, nm);
		return;
	} else if (p->op & V_INDF) {
		const char *r = xval(s, p->t);
		part q2 = *p;
		q2.op = p->op & ~V_INDF;
		if ((q2.op == V_XA || q2.op == V_XAT) && r && *r)
			q2.t = (char *)r;
		lg(HIBR_LTRC, "indirect with modifier via %s", p->t);
		xvar2(s, &q2, b, m, r && *r ? xbyname(s, r) : 0);
		return;
	} else if (p->op == V_IND) {
		const char *r = xval(s, p->t);
		if (!r || !*r)
			return;
		lg(HIBR_LTRC, "indirect: %s names %s", p->t, r);
		v = xbyname(s, r);
		xvar2(s, p, b, m, v);
		return;
	} else if (p->op == V_LEN && (p->t[0] == '@' || p->t[0] == '*') &&
		   !p->t[1]) {
		a = xnum(s, (long)s->ac);
		lg(HIBR_LTRC, "${#%c} is how many parameters there are", p->t[0]);
		xput(b, m, a, strlen(a), 1);
		return;
	} else if ((p->t[0] == '@' || p->t[0] == '*') && !p->t[1] &&
		   (p->op == V_DEF || p->op == V_ASG || p->op == V_ERR) &&
		   xposok(s, p)) {
		vec *lst = vb_get(s);
		xposlist(s, lst);
		xlist(s, p, b, m, lst, 1, lst->n, p->t[0] == '*');
		vb_put(s, lst);
		return;
	} else if ((p->t[0] == '@' || p->t[0] == '*') && !p->t[1] &&
		   (p->op == V_NONE || xper(p->op))) {
		vec *lst = vb_get(s);
		xposlist(s, lst);
		if (p->op == V_NONE)
			xlist(s, p, b, m, lst, 1, lst->n, p->t[0] == '*');
		else
			xlistop(s, p, b, m, lst, 1, p->t[0] == '*');
		vb_put(s, lst);
		return;
	} else if (p->t[0] == '*' && !p->t[1]) {
		v = xjoin(s, xsep(s, p->q || s->strict));
	} else {
		v = xval(s, p->t);
	}
	xvar2(s, p, b, m, v);
	x_aks = 0;
}

/* True for a byte that needs no escape in a backslash quoted word. */
int xqsafe(int c, int first)
{
	if (c >= 0x80 || isalnum(c) || strchr("_./-:=@+%", c))
		return 1;
	return !first && (c == '~' || c == '#');
}

/* Quote a value so that reading it back gives the same string. */
char *xquote(sh *s, const char *v, int bs)
{
	str o;
	const char *p;
	unsigned c;
	int ctl = 0;
	char *r;

	for (p = v; *p; p++)
		if ((unsigned char)*p < 32 || (unsigned char)*p == 127)
			ctl = 1;
	s_init(&o);
	if (!ctl && bs && *v) {
		for (p = v; *p; p++) {
			if (!xqsafe((unsigned char)*p, p == v))
				s_ch(&o, '\\');
			s_ch(&o, *p);
		}
	} else if (!ctl) {
		s_sq(&o, v);
	} else {
		s_cat(&o, "$'");
		for (p = v; *p; p++) {
			c = (unsigned char)*p;
			if (*p == '\n')
				s_cat(&o, "\\n");
			else if (*p == '\t')
				s_cat(&o, "\\t");
			else if (*p == '\r')
				s_cat(&o, "\\r");
			else if (*p == '\\' || *p == '\'') {
				s_ch(&o, '\\');
				s_ch(&o, *p);
			} else if (c < 32 || c == 127) {
				s_ch(&o, '\\');
				s_ch(&o, (char)('0' + ((c >> 6) & 7)));
				s_ch(&o, (char)('0' + ((c >> 3) & 7)));
				s_ch(&o, (char)('0' + (c & 7)));
			} else
				s_ch(&o, *p);
		}
		s_ch(&o, '\'');
	}
	r = ar_dup(s->xa, o.p ? o.p : "", o.n);
	s_free(&o);
	return r;
}

/* Read the variable a piece of text names, subscripts and all, split as
   bi_keys splits any target given as text; on a copy, never cut in place,
   since the text is a variable's own value (Gitea #471). */
const char *xbyname(sh *s, const char *r)
{
	char *w, *br, *ke;
	const char *v;
	vec *ks;

	if (!strchr(r, '['))
		return xval(s, r);
	w = ar_dup(s->xa, r, strlen(r));
	ks = vb_get(s);
	br = bi_keys(s, w, 0, ks, &ke);
	v = br ? hibr_getp(s, w, (char **)ks->p, (int)ks->n) : 0;
	lg(HIBR_LTRC, "indirect %s reached %s", r, v ? v : "(unset)");
	vb_put(s, ks);
	return v;
}

/* Add an operator's word as written: its own text splits and globs, what
   expands inside it follows the usual rules, and its quotes still protect.
   keep says whether an @ list inside it stays a list: it does for - and +,
   and not for =, whose value is the one string assigned. */
const char *xarg(sh *s, part *p, str *b, str *m, int keep)
{
	char *mk;
	unsigned b0 = x_brkn;
	char *a = xone_fq(s, p->arg, &mk, (keep ? HIBR_XBRK : 0) |
			  (p->q ? HIBR_XONE | HIBR_XNOTIL : HIBR_XONE));
	size_t n = strlen(a), i;
	int brk = 0;

	if (!mk || (p->q && x_brkn == b0)) {
		xput(b, m, a, n, p->q);
		return a;
	}
	s_add(b, a, n);
	s_grow(m, n);
	for (i = 0; i < n; i++) {
		unsigned char c = (unsigned char)mk[i];

		if (c >= 2) {
			brk = 1;
			m->p[m->n + i] = (char)(p->q ? 2 : c);
		} else {
			m->p[m->n + i] = p->q || c ? 1 : 0;
		}
	}
	m->n += n;
	m->p[m->n] = 0;
	if (brk)
		x_brkn++;
	return a;
}

/* Whether set -u refuses an unset variable under this operator: all but
   the four that exist to deal with one, as in bash (Gitea #442). */
int xucheck(int op)
{
	return op != V_DEF && op != V_ASG && op != V_ERR && op != V_ALT &&
	       op != V_KEYS && op != V_IND && op != V_NAMES && !(op & V_INDF);
}

/* set -u found an unset variable: say which, and stop as bash does -- 127
   for the shell of a -c command itself, 1 for a script, an interactive
   shell and any subshell. */
void xunset(sh *s, const char *nm)
{
	lg(HIBR_LERR, "%s: unbound variable", nm);
	s->st = !s->it && (s->sopt & O_DASHC) && (long)getpid() == s->pid ?
		127 : 1;
	s->stop = 1;
	if (!s->it)
		s->quit = 1;
}

/* The replacement of ${x/pat/rep}, and with patsub_replacement on its
   quote mask, so an unquoted & in it can stand for the match. */
char *xrepw(sh *s, part *p, char **mk)
{
	char *r;

	*mk = 0;
	if (!p->arg || !p->arg->nx)
		return (char *)"";
	if (!(s->sopt & O_PATSUB))
		return xone(s, p->arg->nx);
	r = xone_q(s, p->arg->nx, mk);
	if (!*mk) {
		*mk = ar_alloc(s->xa, strlen(r) + 1);
		memset(*mk, 0, strlen(r) + 1);
	}
	return r;
}

/* Apply the parameter modifier to a resolved value; @Q and @K of an unset variable give nothing at all, as in bash, since '' would be a value it never had. */
void xvar2(sh *s, part *p, str *b, str *m, const char *v)
{
	char *a, *rep, *rmk;
	int set = v != 0;
	int ok = set && (!p->col || *v);

	if (!v && s->uset && p->op != V_NONE && xucheck(p->op)) {
		xunset(s, p->t);
		return;
	}
	switch (p->op) {
	case V_XQ:
	case V_XK:
	case V_XKW:
		if (!set)
			return;
		a = xquote(s, v, 0);
		xput(b, m, a, strlen(a), 1);
		return;
	case V_XAT: {
		var *vr = set ? xvref(s, p->t) : 0;
		str f;

		if (!vr)
			return;
		s_init(&f);
		b_flags(vr, &f);
		XV(s, p, b, m, f.p ? f.p : "", f.n);
		s_free(&f);
		return;
	}
	case V_XA: {
		var *vr = xvref(s, p->t);
		const char *ev = v;
		str f, o;

		if (!vr || (!set && !vr->am))
			return;
		if (vr->am) {
			char *zero[] = { "0", 0 };

			ev = v_getp(s, vr->k, zero, 1);
		}
		s_init(&f);
		s_init(&o);
		b_flags(vr, &f);
		if (f.n) {
			s_cat(&o, "declare -");
			s_cat(&o, f.p);
			s_ch(&o, ' ');
		}
		s_cat(&o, vr->k);
		if (ev) {
			s_ch(&o, '=');
			s_cat(&o, xquote(s, ev, 0));
		}
		XV(s, p, b, m, o.p, o.n);
		s_free(&f);
		s_free(&o);
		return;
	}
	case V_XP: {
		char *t;

		if (!set)
			return;
		t = pr_make(s, v);
		XV(s, p, b, m, t ? t : "", t ? strlen(t) : 0);
		free(t);
		return;
	}
	case V_XE: {
		str t;
		s_init(&t);
		pf_esc(&t, v ? v : "", PF_OCT | PF_CTL);
		XV(s, p, b, m, t.p ? t.p : "", t.n);
		s_free(&t);
		return;
	}
	case V_LEN:
		a = xnum(s, v ? (long)u8n(v, strlen(v)) : 0);
		xput(b, m, a, strlen(a), 1);
		return;
	case V_DEF:
		if (!ok) {
			xarg(s, p, b, m, 1);
			return;
		}
		break;
	case V_ASG:
		if (!ok) {
			char **aks = x_aks;
			int ank = x_ank;

			x_aks = 0;
			if (p->arr && aks) {
				a = (char *)xarg(s, p, b, m, 0);
				v_setp(s, p->t, aks, ank, a);
				return;
			}
			if (!isalpha((unsigned char)p->t[0]) && p->t[0] != '_') {
				lg(HIBR_LERR, "$%s: cannot assign in this way", p->t);
				s->st = 1;
				s->stop = 1;
				if (!s->it)
					s->quit = 1;
				return;
			}
			hibr_set(s, p->t, xarg(s, p, b, m, 0), 0);
			return;
		}
		break;
	case V_ERR:
		if (!ok) {
			a = xone(s, p->arg);
			lg(HIBR_LERR, "%s: %s", p->t, *a ? a : "parameter not set");
			s->st = 1;
			s->stop = 1;
			if (!s->it)
				s->quit = 1;
			return;
		}
		break;
	case V_ALT:
		if (ok)
			xarg(s, p, b, m, 1);
		return;
	case V_RS:
	case V_RL:
	case V_SS:
	case V_SL:
		if (!v)
			return;
		a = xtrim(s, v, xpat(s, p->arg), p->op);
		XV(s, p, b, m, a, strlen(a));
		return;
	case V_UP:
	case V_UPALL:
	case V_LOW:
	case V_LOWALL: {
		str cs;
		if (!v)
			return;
		s_init(&cs);
		if (p->arg)
			u8casep(&cs, v, p->op == V_UP || p->op == V_UPALL,
				p->op == V_UP || p->op == V_LOW, xpat(s, p->arg));
		else
			u8cased(&cs, v, p->op == V_UP || p->op == V_UPALL,
				p->op == V_UP || p->op == V_LOW);
		a = ar_dup(s->xa, cs.p ? cs.p : "", cs.n);
		s_free(&cs);
		XV(s, p, b, m, a, strlen(a));
		return;
	}
	case V_SUBSTR: {
		long off, len, n;
		if (!p->arr && p->t[0] && !p->t[1] &&
		    (p->t[0] == '*' || p->t[0] == '@')) {
			vec *lst = vb_get(s);
			xposlist(s, lst);
			xslice(s, p, lst->n, &off, &len);
			xlist(s, p, b, m, lst, (size_t)off, (size_t)(off + len),
			      p->t[0] == '*');
			vb_put(s, lst);
			return;
		}
		if (!v) {
			return;
		} else {
			size_t bn = strlen(v), bo, be;

			n = (long)u8n(v, bn);
			xslice(s, p, (size_t)n, &off, &len);
			bo = u8off(v, bn, (size_t)off);
			be = u8off(v, bn, (size_t)(off + len));
			XV(s, p, b, m, v + bo, be - bo);
		}
		return;
	}
	case V_SUB:
	case V_SUBA:
		if (!v)
			return;
		rep = xrepw(s, p, &rmk);
		a = xrepl(s, v, xpat(s, p->arg), rep, rmk, p->op == V_SUBA);
		XV(s, p, b, m, a, strlen(a));
		return;
	case V_SUBP:
	case V_SUBF:
		if (!v)
			return;
		rep = xrepw(s, p, &rmk);
		a = xrepl_a(s, v, xpat(s, p->arg), rep, rmk, p->op == V_SUBF);
		XV(s, p, b, m, a, strlen(a));
		return;
	}
	if (v) {
		XV(s, p, b, m, v, strlen(v));
		return;
	}
	if (s->uset && p->op == V_NONE)
		xunset(s, p->t);
}

/* Expand one word part into the output buffer. */
void xpart(sh *s, part *p, str *b, str *m)
{
	char *a;

	switch (p->k) {
	case P_TXT:
		xput(b, m, p->t, p->n, p->q);
		return;
	case P_VAR:
		xvar(s, p, b, m);
		return;
	case P_CMD:
		a = xcap(s, p->t);
		XV(s, p, b, m, a, strlen(a));
		return;
	case P_PSUB:
		a = xpsub(s, p);
		xput(b, m, a, strlen(a), 1);
		return;
	case P_ARI:
		a = xnum(s, ax_text(s, p));
		XV(s, p, b, m, a, strlen(a));
		return;
	}
}

/* The alternative list of an extended group, as a run of patterns. */
const char *gnext(const char *a, const char *close)
{
	int d = 0;

	for (; a < close; a++) {
		if (*a == '(')
			d++;
		else if (*a == ')')
			d--;
		else if (*a == '|' && !d)
			return a;
	}
	return close;
}

/* Match !(list) by finding a split the list does not cover. */
int gneg(const char *body, const char *close, const char *rest, const char *t)
{
	const char *a, *b;
	size_t i, n = strlen(t);
	str x;
	int bad;

	for (i = 0; i <= n; i++) {
		if (i < n && ((unsigned char)t[i] & 0xC0) == 0x80)
			continue;
		if (!gmatch(rest, t + i))
			continue;
		bad = 0;
		for (a = body; a <= close && !bad; a = b + 1) {
			b = gnext(a, close);
			s_init(&x);
			s_add(&x, a, (size_t)(b - a));
			{
				str y;
				s_init(&y);
				s_add(&y, t, i);
				if (gmatch(x.p ? x.p : "", y.p ? y.p : ""))
					bad = 1;
				s_free(&y);
			}
			s_free(&x);
			if (b >= close)
				break;
		}
		if (!bad)
			return 1;
	}
	return 0;
}

/* Whether one of a group's alternatives matches the whole of t. */
int galt(const char *body, const char *close, const char *t)
{
	const char *a, *b;
	str x;
	int ok = 0;

	for (a = body; a <= close && !ok; a = b + 1) {
		b = gnext(a, close);
		s_init(&x);
		s_add(&x, a, (size_t)(b - a));
		ok = gmatch(x.p ? x.p : "", t);
		s_free(&x);
		if (b >= close)
			break;
	}
	return ok;
}

/* A repeated group, *( or +(, one of whose alternatives can match nothing,
   and what follows it: each repetition takes at least one character, so it
   cannot recurse without end (Gitea #428: `*(*)y` was a stack overflow),
   and +( may also stand for one empty repetition. A group whose
   alternatives all take a character is matched the cheaper way in gext. */
int gxrep(int op, const char *body, const char *close, const char *rest,
	 const char *t)
{
	size_t n = strlen(t), j;
	str star, sub;
	int ok = 0;

	if (op == '+' && galt(body, close, "") && gmatch(rest, t))
		return 1;
	s_init(&star);
	s_cat(&star, "*(");
	s_add(&star, body, (size_t)(close - body));
	s_ch(&star, ')');
	s_cat(&star, rest);
	s_init(&sub);
	for (j = 1; j <= n && !ok; j++) {
		if (j < n && ((unsigned char)t[j] & 0xC0) == 0x80)
			continue;
		sub.n = 0;
		s_add(&sub, t, j);
		if (galt(body, close, sub.p) && gmatch(star.p, t + j))
			ok = 1;
	}
	s_free(&sub);
	s_free(&star);
	return ok;
}

/* Match one extended group -- ?( *( +( @( !( -- and what follows it. */
int gext(const char *p, const char *t)
{
	int op = *p, d = 1, ok = 0;
	const char *body = p + 2, *close, *rest, *a, *b;
	str x;

	for (close = body; *close; close++) {
		if (*close == '(')
			d++;
		else if (*close == ')' && !--d)
			break;
	}
	if (!*close)
		return 0;
	rest = close + 1;
	if (op == '!')
		return gneg(body, close, rest, t);
	if ((op == '?' || op == '*') && gmatch(rest, t))
		return 1;
	if ((op == '*' || op == '+') && galt(body, close, ""))
		return gxrep(op, body, close, rest, t);
	for (a = body; a <= close && !ok; a = b + 1) {
		b = gnext(a, close);
		if (b > a || op == '?' || op == '@') {
			s_init(&x);
			s_add(&x, a, (size_t)(b - a));
			if ((op == '*' || op == '+') && b > a) {
				s_ch(&x, '*');
				s_ch(&x, '(');
				s_add(&x, body, (size_t)(close - body));
				s_ch(&x, ')');
			}
			s_cat(&x, rest);
			ok = gmatch(x.p ? x.p : "", t);
			s_free(&x);
		}
		if (b >= close)
			break;
	}
	return ok;
}

/* Whether a character beyond ASCII is in a class: a letter of a script
   whose case pairs u8case knows (Latin, Greek, Cyrillic, Armenian) is
   alpha and upper or lower, U+0080 to U+009F and the line and paragraph
   separators are control characters, anything else prints, and the rest are
   ASCII's alone -- bash answers from the locale, which hibr does not
   read (ADR 0021). */
int gclassu(const char *nm, size_t n, unsigned c)
{
	int up = u8case(c, 0) != c, lo = u8case(c, 1) != c;
	int ctl = c < 0xA0 || c == 0x2028 || c == 0x2029;

	if (n != 5)
		return 0;
	if (!memcmp(nm, "alpha", 5) || !memcmp(nm, "alnum", 5))
		return up || lo;
	if (!memcmp(nm, "upper", 5))
		return up;
	if (!memcmp(nm, "lower", 5))
		return lo;
	if (!memcmp(nm, "print", 5) || !memcmp(nm, "graph", 5))
		return !ctl;
	if (!memcmp(nm, "cntrl", 5))
		return ctl;
	return 0;
}

/* Whether a byte is in a POSIX character class, named by its n bytes:
   [:alpha:], [:space:] and the rest, in the C locale. An unknown name
   holds nothing. */
int gclass(const char *nm, size_t n, int c)
{
	if (n == 6)
		return !memcmp(nm, "xdigit", 6) && isxdigit(c);
	if (n != 5)
		return 0;
	switch (nm[0]) {
	case 'a':
		if (!memcmp(nm, "alnum", 5))
			return isalnum(c) != 0;
		return !memcmp(nm, "alpha", 5) && isalpha(c);
	case 'b': return !memcmp(nm, "blank", 5) && (c == ' ' || c == '\t');
	case 'c': return !memcmp(nm, "cntrl", 5) && iscntrl(c);
	case 'd': return !memcmp(nm, "digit", 5) && isdigit(c);
	case 'g': return !memcmp(nm, "graph", 5) && isgraph(c);
	case 'l': return !memcmp(nm, "lower", 5) && islower(c);
	case 'p':
		if (!memcmp(nm, "print", 5))
			return isprint(c) != 0;
		return !memcmp(nm, "punct", 5) && ispunct(c);
	case 's': return !memcmp(nm, "space", 5) && isspace(c);
	case 'u': return !memcmp(nm, "upper", 5) && isupper(c);
	}
	return 0;
}

#ifndef GCH
#define GCH(t, cp) (((unsigned char)*(t) & 0x80) ? gch((t), &(cp)) : \
		    ((cp) = (unsigned char)*(t), 1))
#endif
#ifndef GSKIP
#define GSKIP(t) (((unsigned char)*(t) & 0x80) ? gskip(t) : 1)
#endif

/* How many bytes the character at t takes, for a caller that steps over
   it without looking. */
int gskip(const char *t)
{
	unsigned cp;

	return gch(t, &cp);
}

/* One character of NUL-terminated text: its code point into *cp and its
   length in bytes returned -- a byte that does not begin a whole UTF-8
   character is one character of its own. */
int gch(const char *t, unsigned *cp)
{
	if (!((unsigned char)*t & 0x80)) {
		*cp = (unsigned char)*t;
		return 1;
	}
	return u8dec(t, 4, cp);
}

/* Read the bracket expression opening at p: its closing ] into *end (0
   when it is never closed, and then the [ is an ordinary character), and whether the
   character c, a code point, is one it takes. A class names ASCII only,
   in the C locale. */
int gbrk(const char *p, unsigned c, const char **end)
{
	int neg = 0, hit = 0, k, l;
	const char *q = p + 1, *e;
	unsigned lo, hi;

	if (*q == '!' || *q == '^') {
		neg = 1;
		q++;
	}
	for (k = 0; *q && (*q != ']' || !k); k++) {
		if (q[0] == '[' && q[1] == ':' &&
		    (e = strstr(q + 2, ":]")) != 0) {
			if (c < 0x80 ? gclass(q + 2, (size_t)(e - q - 2), (int)c) :
			    gclassu(q + 2, (size_t)(e - q - 2), c))
				hit = 1;
			q = e + 2;
			continue;
		}
		if (q[0] == '\\' && q[1]) {
			q++;
			q += GCH(q, lo);
			if (c == lo)
				hit = 1;
			continue;
		}
		l = GCH(q, lo);
		if (q[l] == '-' && q[l + 1] && q[l + 1] != ']') {
			q += l + 1;
			q += GCH(q, hi);
			if (c >= lo && c <= hi)
				hit = 1;
			continue;
		}
		q += l;
		if (c == lo)
			hit = 1;
	}
	*end = *q ? q : 0;
	return hit != neg;
}

/* Match a pattern against text with escapes, star and class support. `?`
   and a bracket each take one character, not one byte, and a star steps a
   character at a time (Gitea #296). */
int gmatch(const char *p, const char *t)
{
	unsigned cp;

	while (*p) {
		if (p[1] == '(' && (*p == '?' || *p == '*' || *p == '+' ||
				    *p == '@' || *p == '!'))
			return gext(p, t);
		if (*p == '*') {
			p++;
			if (!*p)
				return 1;
			while (*t) {
				if (gmatch(p, t))
					return 1;
				t += GSKIP(t);
			}
			return gmatch(p, t);
		}
		if (!*t)
			return 0;
		if (*p == '?') {
			p++;
			t += GSKIP(t);
			continue;
		}
		if (*p == '[') {
			const char *q;
			int l = GCH(t, cp), hit = gbrk(p, cp, &q);
			if (!q) {
				if (*t != '[')
					return 0;
				p++;
				t++;
				continue;
			}
			if (!hit)
				return 0;
			p = q + 1;
			t += l;
			continue;
		}
		if (*p == '\\' && p[1])
			p++;
		if (*p++ != *t++)
			return 0;
	}
	return !*t;
}

/* Remove pattern escapes from a path segment. */
char *gplain(sh *s, const char *p, size_t n)
{
	str b;
	size_t i;
	char *r;

	s_init(&b);
	for (i = 0; i < n; i++) {
		if (p[i] == '\\' && i + 1 < n)
			i++;
		s_ch(&b, p[i]);
	}
	r = ar_dup(s->xa, b.p ? b.p : "", b.n);
	s_free(&b);
	return r;
}

/* True if a segment carries unescaped pattern characters. */
int gmeta(const char *p, size_t n)
{
	size_t i, j;

	for (i = 0; i < n; i++) {
		if (p[i] == '\\') {
			i++;
			continue;
		}
		if (p[i] == '*' || p[i] == '?')
			return 1;
		if ((p[i] == '@' || p[i] == '!' || p[i] == '+') && i + 1 < n &&
		    p[i + 1] == '(')
			return 1;
		if (p[i] != '[')
			continue;
		for (j = i + 2; j < n; j++) {
			if (p[j] == '\\') {
				j++;
				continue;
			}
			if (p[j] == ']')
				return 1;
		}
	}
	return 0;
}

/* True if a field holds an unquoted pattern worth matching. */
int xmeta(const char *t, const char *mk, size_t n)
{
	size_t i, j;

	for (i = 0; i < n; i++) {
		if (mk[i])
			continue;
		if ((t[i] == '?' || t[i] == '*' || t[i] == '+' ||
		     t[i] == '@' || t[i] == '!') && i + 1 < n &&
		    t[i + 1] == '(' && !mk[i + 1])
			return 1;
		if (t[i] == '*' || t[i] == '?')
			return 1;
		if (t[i] != '[')
			continue;
		for (j = i + 2; j < n; j++)
			if (!mk[j] && t[j] == ']')
				return 1;
	}
	return 0;
}

/* Match a dotfile, which only a leading dot the pattern spells out may take. */
int gdot(const char *p, const char *t)
{
	return gdotn(p, t, 0);
}

/* gdot at a depth of repeated groups unrolled: a group whose alternative is
   itself a group can unroll for ever, and one that deep spells out no dot. */
int gdotn(const char *p, const char *t, int dep)
{
	const char *close, *a, *b;
	int d = 1, ok = 0;
	str x;

	if (dep > 32)
		return 0;
	if (*p == '.' || (*p == '\\' && p[1] == '.'))
		return gmatch(p, t);
	if (!*p || p[1] != '(' || !strchr("?*+@", *p))
		return 0;
	for (close = p + 2; *close; close++) {
		if (*close == '(')
			d++;
		else if (*close == ')' && !--d)
			break;
	}
	if (!*close)
		return 0;
	if ((*p == '?' || *p == '*') && gdotn(close + 1, t, dep + 1))
		return 1;
	for (a = p + 2; a <= close && !ok; a = b + 1) {
		b = gnext(a, close);
		if (b > a) {
			s_init(&x);
			s_add(&x, a, (size_t)(b - a));
			if (*p == '*' || *p == '+') {
				s_cat(&x, "*(");
				s_add(&x, p + 2, (size_t)(close - p - 2));
				s_ch(&x, ')');
			}
			s_cat(&x, close + 1);
			ok = gdotn(x.p, t, dep + 1);
			s_free(&x);
		}
		if (b >= close)
			break;
	}
	return ok;
}

/* Order directory entries for stable glob output. */
int gcmp(const void *a, const void *b)
{
	return strcmp(*(char *const *)a, *(char *const *)b);
}

/* Walk a path pattern against the filesystem. */
void gwalk(sh *s, str *dir, const char *pat, vec *out, int *cnt)
{
	const char *sl = strchr(pat, '/');
	size_t sn = sl ? (size_t)(sl - pat) : strlen(pat);
	struct stat st;
	DIR *d;
	struct dirent *de;
	vec names = { 0, 0, 0 };
	size_t i, keep = dir->n;
	char *seg;

	if (sn == 2 && pat[0] == '*' && pat[1] == '*') {
		vec subs = { 0, 0, 0 };
		size_t q;
		if (sl) {
			gwalk(s, dir, sl + 1, out, cnt);
		} else {
			d = opendir(dir->n ? dir->p : ".");
			if (d) {
				while ((de = readdir(d))) {
					if (de->d_name[0] == '.')
						continue;
					s_cat(dir, de->d_name);
					v_add(out, ar_dup(s->xa, dir->p, dir->n));
					(*cnt)++;
					dir->n = keep;
					dir->p[keep] = 0;
				}
				closedir(d);
			}
		}
		d = opendir(dir->n ? dir->p : ".");
		if (!d)
			return;
		while ((de = readdir(d))) {
			if (de->d_name[0] == '.')
				continue;
			s_cat(dir, de->d_name);
			if (gisdir(de, dir->p, &st))
				v_add(&subs, xs(de->d_name));
			dir->n = keep;
			dir->p[keep] = 0;
		}
		closedir(d);
		if (subs.n > 1)
			qsort(subs.p, subs.n, sizeof *subs.p, gcmp);
		for (q = 0; q < subs.n; q++) {
			s_cat(dir, (char *)subs.p[q]);
			s_ch(dir, '/');
			gwalk(s, dir, pat, out, cnt);
			dir->n = keep;
			dir->p[keep] = 0;
			free(subs.p[q]);
		}
		v_free(&subs);
		return;
	}
	if (!gmeta(pat, sn)) {
		seg = gplain(s, pat, sn);
		s_cat(dir, seg);
		if (sl) {
			s_ch(dir, '/');
			gwalk(s, dir, sl + 1, out, cnt);
		} else if (stat(dir->p, &st) == 0) {
			v_add(out, ar_dup(s->xa, dir->p, dir->n));
			(*cnt)++;
		}
		dir->n = keep;
		if (dir->p)
			dir->p[keep] = 0;
		return;
	}
	seg = ar_dup(s->xa, pat, sn);
	d = opendir(dir->n ? dir->p : ".");
	if (!d) {
		lg(HIBR_LTRC, "glob: cannot open %s", dir->n ? dir->p : ".");
		return;
	}
	while ((de = readdir(d))) {
		if (!strcmp(de->d_name, ".") || !strcmp(de->d_name, ".."))
			continue;
		if (de->d_name[0] == '.' ? !gdot(seg, de->d_name) :
		    !gmatch(seg, de->d_name))
			continue;
		v_add(&names, xs(de->d_name));
	}
	closedir(d);
	if (names.n > 1)
		qsort(names.p, names.n, sizeof *names.p, gcmp);
	for (i = 0; i < names.n; i++) {
		s_cat(dir, (char *)names.p[i]);
		if (sl) {
			s_ch(dir, '/');
			gwalk(s, dir, sl + 1, out, cnt);
		} else {
			v_add(out, ar_dup(s->xa, dir->p, dir->n));
			(*cnt)++;
		}
		dir->n = keep;
		if (dir->p)
			dir->p[keep] = 0;
		free(names.p[i]);
	}
	v_free(&names);
}

/* Add one expanded field whose every byte came from a quoted part. */
void xoutq(sh *s, vec *out, vec *outm, const char *t, size_t n)
{
	char *mk;

	if (!outm) {
		v_add(out, ar_dup(s->xa, t ? t : "", n));
		return;
	}
	mk = ar_alloc(s->xa, n + 1);
	memset(mk, 1, n);
	xout(s, out, outm, t, mk, n);
}

/* Pad a mask vector with unquoted entries until it matches its field vector. */
void xpad(vec *out, vec *outm)
{
	if (!outm)
		return;
	while (outm->n < out->n)
		v_add(outm, 0);
}

/* The ] that closes the subscript opened just before r, or null: a byte
   the mask marks -- quoted, or what an expansion made -- is key text and
   never closes or opens anything, and a [ written in the key nests, as in
   bash, so m["a]b"] and m[x[y]z] are each one key. mk is aligned with r,
   whose [ is r[-1]; a [ that is itself quoted, as in unset 'm[k]', opens
   a target written whole in quotes, read as plain text the way bash
   reads one. */
char *xsubend(const char *r, const char *mk)
{
	const char *p = strchr(r, ']');
	int d = 0;

	if (mk && mk[-1])
		mk = 0;
	if (p && !memchr(r, '[', (size_t)(p - r)) && (!mk || !mk[p - r]))
		return (char *)p;
	for (p = r; (p = strpbrk(p, "[]")) != 0; p++) {
		if (mk && mk[p - r])
			continue;
		if (*p == '[')
			d++;
		else if (!d--)
			return (char *)p;
	}
	return 0;
}

/* Resolve a subscript, treating one holding a quoted byte as a literal key;
   a byte an unquoted expansion made (X_MEXP alone) is not quoted. */
char *xkey_q(sh *s, const char *nm, char *t, const char *mk)
{
	size_t i;

	if (mk)
		for (i = 0; t[i]; i++)
			if (mk[i] && mk[i] != X_MEXP) {
				lg(HIBR_LTRC, "subscript '%s' quoted, literal", t);
				return t;
			}
	return xkey(s, nm, t);
}

/* Expand one field, globbing it when it holds unquoted patterns and set -f is off; under set -f a word with pattern characters is the word, as in bash. */
void xfield(sh *s, const char *t, const char *mk, size_t n, vec *out,
	    vec *outm)
{
	str pat, dir;
	size_t i, o0;
	int cnt = 0;

	if (!xmeta(t, mk, n) || (s->sopt & O_NOGLOB)) {
		xout(s, out, outm, t, mk, n);
		return;
	}
	s_init(&pat);
	for (i = 0; i < n; i++) {
		if (mk[i] && t[i] && strchr("*?[\\()|!@+", t[i]))
			s_ch(&pat, '\\');
		s_ch(&pat, t[i]);
	}
	s_init(&dir);
	o0 = out->n;
	if (pat.p[0] == '/') {
		s_ch(&dir, '/');
		gwalk(s, &dir, pat.p + 1, out, &cnt);
	} else {
		gwalk(s, &dir, pat.p, out, &cnt);
	}
	if (out->n - o0 > 1)
		qsort(out->p + o0, out->n - o0, sizeof *out->p, gcmp);
	if (!cnt && (s->sopt & O_FAILGLOB)) {
		lg(HIBR_LERR, "no match: %.*s", (int)n, t);
		s->xerr = 1;
	} else if (!cnt && (s->sopt & O_NULLGLOB))
		lg(HIBR_LTRC, "no match for %.*s, dropping the word", (int)n,
		   t);
	else if (!cnt)
		xout(s, out, outm, t, mk, n);
	else {
		xpad(out, outm);
		lg(HIBR_LTRC, "glob matched %d paths", cnt);
	}
	s_free(&dir);
	s_free(&pat);
}

/* Whether IFS holds a character that is not whitespace, which splits differently. */
int xifsnws(const char *ifs)
{
	return ifs[strspn(ifs, " \t\n")] != 0;
}

/* Whether byte i of b is an IFS character that splits: unquoted, and in ifs. */
int xifsat(const char *b, const char *m, size_t i, const char *ifs)
{
	return (!m || !m[i]) && *ifs && strchr(ifs, b[i]);
}

/* Whether byte i of b is IFS whitespace. */
int xifsws(const char *b, const char *m, size_t i, const char *ifs)
{
	return (b[i] == ' ' || b[i] == '\t' || b[i] == '\n') && xifsat(b, m, i, ifs);
}

/* The next field of POSIX splitting from *p, as [*fs, *fe); 0 when none is left.
   IFS whitespace collapses; any other IFS character ends a field on its own, so
   two in a row make an empty one; a field still open at the end counts only if
   it is not empty, so a single delimiter at the very end makes none. */
int xifs(const char *b, const char *m, size_t n, size_t *p, const char *ifs,
	 size_t *fs, size_t *fe)
{
	size_t i = *p;

	if (!i)
		while (i < n && xifsws(b, m, i, ifs))
			i++;
	if (i >= n) {
		*p = n;
		return 0;
	}
	*fs = i;
	while (i < n && !xifsat(b, m, i, ifs))
		i++;
	*fe = i;
	if (i >= n) {
		*p = n;
		return *fe > *fs;
	}
	if (xifsws(b, m, i, ifs)) {
		while (i < n && xifsws(b, m, i, ifs))
			i++;
		if (i < n && xifsat(b, m, i, ifs))
			i++;
	} else {
		i++;
	}
	while (i < n && xifsws(b, m, i, ifs))
		i++;
	*p = i;
	return 1;
}

/* Split n expanded bytes into fields on unquoted IFS characters. */
void xsplitn(sh *s, const char *t, const char *mk, size_t n, vec *out,
	     vec *outm)
{
	const char *ifs = sh_ifs(s);
	size_t i = 0, st, fs, fe;

	if (!ifs)
		ifs = " \t\n";
#ifdef HIBR_CENSUS
	for (st = 0; st < n && *ifs; st++)
		if (!mk[st] && strchr(ifs, t[st])) {
			ce_exp(s, "split", t, n);
			break;
		}
#endif
	if (xifsnws(ifs)) {
		while (xifs(t, mk, n, &i, ifs, &fs, &fe))
			xfield(s, t + fs, mk + fs, fe - fs, out, outm);
		return;
	}
	while (i < n) {
		while (i < n && !mk[i] && *ifs && strchr(ifs, t[i]))
			i++;
		if (i >= n)
			break;
		st = i;
		while (i < n && !(!mk[i] && *ifs && strchr(ifs, t[i])))
			i++;
		xfield(s, t + st, mk + st, i - st, out, outm);
	}
}

/* Split an expanded buffer into fields. With brk set it may hold field
   breaks between the elements of an @ list, which end a field whatever
   IFS says: each piece between them is split on its own, and an empty
   piece is a field only beside a quoted break, as "x$@y" keeps an empty
   element and $@ drops one (Gitea #440). */
void xsplit(sh *s, str *b, str *m, vec *out, vec *outm, int brk)
{
	size_t i, st = 0;
	int pb = 0;

	if (!brk) {
		xsplitn(s, b->p, m->p, b->n, out, outm);
		return;
	}
	for (i = 0; i <= b->n; i++) {
		int nb = i < b->n ? (unsigned char)m->p[i] : 0;

		if (i < b->n && nb < 2)
			continue;
		if (i > st)
			xsplitn(s, b->p + st, m->p + st, i - st, out, outm);
		else if (pb == 2 || nb == 2)
			xout(s, out, outm, "", 0, 0);
		pb = nb;
		st = i + 1;
	}
}

/* A buffer about to be used whole: each field break becomes the space it
   stands for, quoted as its list was. */
void xunbrk(str *m)
{
	size_t i;
	unsigned char c;

	for (i = 0; i < m->n; i++) {
		c = (unsigned char)m->p[i] & (unsigned char)~X_MEXP;
		if (c >= 2)
			m->p[i] = (char)((c == 2) | (m->p[i] & X_MEXP));
	}
}

/* True if a word carries any quoted part. */
int w_hasq(word *w)
{
	part *p;

	for (p = w->p; p; p = p->nx)
		if (p->q)
			return 1;
	return 0;
}

/* What a ~ prefix names: home, a user, the working directory, the stack. */
const char *xtilde1(sh *s, const char *t, size_t n)
{
	struct passwd *pw;
	str who;
	const char *r = 0;
	long k;

	if (!n)
		return hibr_get(s, "HOME");
	if (n == 1 && *t == '+')
		return hibr_get(s, "PWD");
	if (n == 1 && *t == '-')
		return hibr_get(s, "OLDPWD");
	if (isdigit((unsigned char)*t) || ((*t == '+' || *t == '-') && n > 1)) {
		int back = *t == '-';
		k = atol(t + (*t == '+' || *t == '-' ? 1 : 0));
		return dir_at(s, back ? -(k + 1) : k);
	}
	s_init(&who);
	s_add(&who, t, n);
	pw = getpwnam(who.p ? who.p : "");
	if (pw)
		r = ar_dup(s->xa, pw->pw_dir, strlen(pw->pw_dir));
	s_free(&who);
	return r;
}

/* Expand a leading ~ in a word; how many bytes of its first part that used. */
size_t xtilde(sh *s, word *w, str *b, str *m)
{
	part *p = w->p;
	const char *h;
	size_t n = 0;

	if (!p || p->k != P_TXT || p->q || !p->n || p->t[0] != '~')
		return 0;
	while (1 + n < p->n && p->t[1 + n] != '/')
		n++;
	if (1 + n == p->n && p->nx) {
		lg(HIBR_LTRC, "a quoted or expanded tilde prefix is not a login name");
		return 0;
	}
	h = xtilde1(s, p->t + 1, n);
	if (!h)
		return 0;
	lg(HIBR_LTRC, "~%.*s is %s", (int)n, p->t + 1, h);
	xput(b, m, h, strlen(h), 1);
	return 1 + n;
}

/* Expand each ~ after an assignment's = and after each : in its value, as bash
   does; how many bytes of the first part that used. */
size_t xtilde_asg(sh *s, word *w, str *b, str *m)
{
	part *p = w->p;
	const char *t, *h;
	size_t n, i = 0, e;

	if (!p || p->k != P_TXT || p->q)
		return 0;
	t = p->t;
	n = p->n;
	while (i < n && (isalnum((unsigned char)t[i]) || t[i] == '_'))
		i++;
	if (i < n && t[i] == '[')
		while (i < n && t[i] != ']')
			i++;
	if (i < n && t[i] == ']')
		i++;
	if (i < n && t[i] == '+')
		i++;
	if (!i || i >= n || t[i] != '=')
		return 0;
	xput(b, m, t, ++i, 0);
	while (i < n) {
		if (t[i] == '~') {
			for (e = i + 1; e < n && t[e] != '/' && t[e] != ':'; e++)
				;
			h = e == n && p->nx ? 0 : xtilde1(s, t + i + 1, e - i - 1);
			if (h) {
				lg(HIBR_LTRC, "assignment ~%.*s is %s", (int)(e - i - 1),
				   t + i + 1, h);
				xput(b, m, h, strlen(h), 1);
				i = e;
			}
		}
		for (e = i; e < n && t[e] != ':'; e++)
			;
		if (e < n)
			e++;
		xput(b, m, t + i, e - i, 0);
		i = e;
	}
	return n;
}

#ifdef HIBR_CENSUS
void xwm_(sh *s, word *w, vec *out, int fl, vec *outm);

/* Expand a word, noting its flags so the census knows what a value may do. */
void xwm(sh *s, word *w, vec *out, int fl, vec *outm)
{
	int o = ce_xfl;

	ce_xfl = fl;
	xwm_(s, w, out, fl, outm);
	ce_xfl = o;
}
#define xwm xwm_
#endif

/* Expand a word into zero or more fields. Under HIBR_XSUB each [ and ] an
   unquoted expansion makes is marked X_MEXP beside its quoting, so a
   subscript's own brackets can be told from a key's -- those two are all
   that decide where one ends, and a quoted part is marked by its quoting
   already. A statement's assignment asks for it only when the parser found
   an unquoted expansion in its subscript (w_subx, kept as arr on the
   word's first part: how many parts the target spans, the value's then
   expanded plainly), so x=$i and m["k$i"]=v pay nothing for it. */
void xwm(sh *s, word *w, vec *out, int fl, vec *outm)
{
	str *b, *m;
	part *p;
	size_t k, xb;
	part first;
	unsigned brk0, xn;
	char *xt;
	int brk;

	if (!w)
		return;
	if (w->p && w->p->nx == 0 && w->p->k == P_VAR &&
	    (w->p->q || s->strict) && !(fl & (HIBR_XONE | HIBR_XPAT))) {
		part *p0 = w->p;
		int i;
		if (!p0->arr && p0->op == V_NONE && p0->t[0] == '@' &&
		    !p0->t[1]) {
			for (i = 0; i < s->ac; i++)
				xoutq(s, out, outm, s->av[i],
				      strlen(s->av[i]));
			return;
		}
		if (!p0->arr && p0->op == V_SUBSTR && p0->t[0] == '@' &&
		    !p0->t[1]) {
			vec *lst = vb_get(s);
			long off, len, k2;
			xposlist(s, lst);
			xslice(s, p0, lst->n, &off, &len);
			for (k2 = off; k2 < off + len; k2++)
				xoutq(s, out, outm, (char *)lst->p[k2],
				      strlen((char *)lst->p[k2]));
			vb_put(s, lst);
			return;
		}
		if (p0->arr && p0->op == V_SUBSTR) {
			char **ks;
			int all, nk;
			vec *lst;
			long off, len, k2;
			if (!xlastat(p0))
				goto normal;
			nk = xkeys(s, p0, &ks, &all);
			if (!all)
				goto normal;
			lst = vb_get(s);
			xaslice(s, p0, ks, nk, lst, &off, &len);
			for (k2 = off; k2 < off + len; k2++)
				xoutq(s, out, outm, (char *)lst->p[k2],
				      strlen((char *)lst->p[k2]));
			vb_put(s, lst);
			return;
		}
		if (p0->arr && (xper(p0->op) || p0->op == V_XKW)) {
			char **ks;
			int all, nk;
			vec *lst, *kl;
			size_t k;
			part q0;
			if (!xlastat(p0))
				goto normal;
			nk = xkeys(s, p0, &ks, &all);
			if (!all)
				goto normal;
			lst = vb_get(s);
			kl = vb_get(s);
			v_list(s, p0->t, ks, nk, lst, 0);
			v_list(s, p0->t, ks, nk, kl, 1);
			q0 = xprep(s, p0);
			for (k = 0; k < lst->n; k++) {
				const char *t;

				if (p0->op == V_XKW) {
					t = k < kl->n ? (char *)kl->p[k] : "";
					xoutq(s, out, outm, t, strlen(t));
					t = (char *)lst->p[k];
				} else {
					t = xop1(s, &q0, (char *)lst->p[k]);
				}
				xoutq(s, out, outm, t, strlen(t));
			}
			vb_put(s, lst);
			vb_put(s, kl);
			return;
		}
		if (p0->arr && (p0->op == V_NONE || p0->op == V_KEYS)) {
			char **ks;
			int all, nk;
			vec *lst;
			size_t k;
			if (!xlastat(p0))
				goto normal;
			nk = xkeys(s, p0, &ks, &all);
			if (!all)
				goto normal;
			lst = vb_get(s);
			v_list(s, p0->t, ks, nk, lst, p0->op == V_KEYS);
			for (k = 0; k < lst->n; k++)
				xoutq(s, out, outm, (char *)lst->p[k],
				      strlen((char *)lst->p[k]));
			vb_put(s, lst);
			return;
		}
	}
normal:
	if ((fl & HIBR_XPAT) && w->p && !w->p->nx && w->p->k == P_TXT &&
	    !w->p->q && w->p->n && w->p->t[0] != '~') {
		xout(s, out, outm, w->p->t, 0, w->p->n);
		return;
	}
	if (w->p && !w->p->nx && w->p->k == P_VAR && !w->p->q && !w->p->arr &&
	    w->p->op == V_NONE && !s->uset && !(fl & HIBR_XPAT) &&
	    !((fl & HIBR_XBRK) && w->p->t[0] == '@' && !w->p->t[1])) {
		const char *v = xval(s, w->p->t), *ifs;
		size_t k, n;
		if (fl & HIBR_XONE) {
			if (s->strict && outm)
				xoutq(s, out, outm, v ? v : "", v ? strlen(v) : 0);
			else
				xout(s, out, outm, v ? v : "", 0,
				     v ? strlen(v) : 0);
			return;
		}
		if (!v)
			return;
		n = strlen(v);
		if (!s->strict) {
			for (k = 0; k < n; k++)
				if (w_meta[(unsigned char)v[k]])
					break;
			if (k == n && (!(ifs = sh_ifs(s)) || !strpbrk(v, ifs))) {
				if (n)
					xout(s, out, outm, v, 0, n);
				return;
			}
		}
	}
	if (w->p && !w->p->nx && w->p->k == P_TXT && !(fl & HIBR_XPAT)) {
		part *p0 = w->p;
		size_t k;
		int plain = 1;
		if (p0->q || ((fl & HIBR_XONE) &&
			      (p0->t[0] != '~' || (fl & HIBR_XNOTIL)) &&
			      !((fl & HIBR_XASG) && memchr(p0->t, '~', p0->n)))) {
			if (p0->q)
				xoutq(s, out, outm, p0->t, p0->n);
			else
				xout(s, out, outm, p0->t, 0, p0->n);
			return;
		}
		for (k = 0; k < p0->n && plain; k++)
			if (strchr("*?[(~ \t\n", p0->t[k]))
				plain = 0;
		if (plain && p0->n && !sh_ifs(s)) {
			xout(s, out, outm, p0->t, 0, p0->n);
			return;
		}
	}
	b = sb_get(s);
	m = sb_get(s);
	brk0 = x_brkn;
	k = 0;
	if (!(fl & HIBR_XASG))
		k = fl & HIBR_XNOTIL ? 0 : xtilde(s, w, b, m);
	else if (w->p && w->p->k == P_TXT && memchr(w->p->t, '~', w->p->n))
		k = xtilde_asg(s, w, b, m);
	p = w->p;
	if (k) {
		first = *p;
		first.t += k;
		first.n -= k;
		xpart(s, &first, b, m);
		p = p->nx;
	}
	if (fl & HIBR_XSUB) {
		xn = w->p->k == P_TXT && w->p->arr ? w->p->arr : (unsigned)-1;
		for (; p; p = p->nx) {
			xb = b->n;
			xpart(s, p, b, m);
			if (p->k != P_TXT && !p->q)
				for (xt = b->p + xb; *(xt += strcspn(xt, "[]")); xt++)
					m->p[xt - b->p] |= X_MEXP;
			if (!--xn) {
				p = p->nx;
				break;
			}
		}
	}
	for (; p; p = p->nx)
		xpart(s, p, b, m);
	brk = x_brkn != brk0;
	if (brk && (fl & (HIBR_XPAT | HIBR_XONE)) && !(fl & HIBR_XBRK))
		xunbrk(m);
	if (fl & HIBR_XPAT) {
		str *q = sb_get(s);
		size_t i;
		for (i = 0; i < b->n; i++) {
			if (m->p[i] && strchr("*?[\\()|!@+", b->p[i]))
				s_ch(q, '\\');
			s_ch(q, b->p[i]);
		}
		xout(s, out, outm, q->p ? q->p : "", 0, q->n);
		sb_put(s, q);
	} else if (fl & HIBR_XONE) {
		xout(s, out, outm, b->p ? b->p : "", m->p, b->n);
	} else if (!b->n) {
		if (w_hasq(w))
			xout(s, out, outm, "", 0, 0);
	} else {
		if (brk)
			xsplit(s, b, m, out, outm, brk);
		else
			xsplitn(s, b->p, m->p, b->n, out, outm);
	}
	sb_put(s, m);
	sb_put(s, b);
}
#ifdef HIBR_CENSUS
#undef xwm
#endif

/* Expand a word into one field, reporting which of its bytes were quoted. */
char *xone_q(sh *s, word *w, char **mask)
{
	return xone_fq(s, w, mask, HIBR_XONE);
}

/* Expand a word to one string with flags, and hand back its quote mask. */
char *xone_fq(sh *s, word *w, char **mask, int fl)
{
	vec *o, *om;
	char *r;

	*mask = 0;
	if (!w)
		return ar_dup(s->xa, "", 0);
	o = vb_get(s);
	om = vb_get(s);
	xwm(s, w, o, fl, om);
	r = o->n ? (char *)o->p[0] : ar_dup(s->xa, "", 0);
	if (om->n == o->n && om->n)
		*mask = (char *)om->p[0];
	vb_put(s, om);
	vb_put(s, o);
	return r;
}

/* Copy a word, replacing one text part with new text. */
word *br_make(sh *s, word *w, part *tgt, const char *txt, size_t tn)
{
	word *nw = ar_alloc(s->xa, sizeof *nw);
	part *p, *c, **t = &nw->p;

	for (p = w->p; p && p != tgt; p = p->nx) {
		c = ar_alloc(s->xa, sizeof *c);
		*c = *p;
		c->nx = 0;
		*t = c;
		t = &c->nx;
	}
	c = ar_alloc(s->xa, sizeof *c);
	c->k = P_TXT;
	c->q = 0;
	c->t = ar_dup(s->xa, txt, tn);
	c->n = tn;
	c->nx = tgt ? tgt->nx : 0;
	*t = c;
	return nw;
}

/* Whether n bytes at p are an integer as a brace range takes one: an
   optional sign and digits, nothing else. */
int br_int(const char *p, size_t n)
{
	size_t i = 0;

	if (n && (*p == '-' || *p == '+'))
		i++;
	if (i >= n)
		return 0;
	for (; i < n; i++)
		if (!isdigit((unsigned char)p[i]))
			return 0;
	return 1;
}

/* Read n bytes at p, which br_int accepted, as a long; 0 when it does not
   fit, which leaves the range as written, as bash does. */
int br_long(const char *p, size_t n, long *v)
{
	str t;
	char *end;
	int ok;

	s_init(&t);
	s_add(&t, p, n);
	errno = 0;
	*v = strtol(t.p, &end, 10);
	ok = errno != ERANGE && *end == 0;
	s_free(&t);
	return ok;
}

/* How wide a range end asks its numbers to be: its own width when it has
   a leading zero, as bash pads {01..10}; 0 otherwise. */
int br_width(const char *p, size_t n)
{
	size_t i = n && (*p == '-' || *p == '+') ? 1 : 0;

	return n - i > 1 && p[i] == '0' ? (int)n : 0;
}

/* Expand {a..b} or {a..b..step} into out, as bash does: whole integers or
   single letters at both ends, a step an integer, numbers padded to the
   wider end when either has a leading zero; anything else is left as it
   was written (Gitea #442). */
int br_range(sh *s, const char *b, size_t n, vec *out)
{
	const char *e = b + n, *d1, *d2 = 0, *x, *y;
	size_t xn, yn;
	long lo, hi, step = 1, v;
	unsigned long span, i, cnt;
	int pad, alpha = 0;

	d1 = 0;
	for (x = b; x + 1 < e; x++)
		if (x[0] == '.' && x[1] == '.') {
			d1 = x;
			break;
		}
	if (!d1)
		return 0;
	for (x = d1 + 2; x + 1 < e; x++)
		if (x[0] == '.' && x[1] == '.') {
			d2 = x;
			break;
		}
	x = d1 + 2;
	xn = (size_t)(d1 - b);
	yn = (size_t)((d2 ? d2 : e) - x);
	y = x;
	x = b;
	if (d2) {
		if (!br_int(d2 + 2, (size_t)(e - d2 - 2)) ||
		    !br_long(d2 + 2, (size_t)(e - d2 - 2), &step) ||
		    step == LONG_MIN)
			return 0;
	}
	if (!step)
		step = 1;
	if (step < 0)
		step = -step;
	if (xn == 1 && yn == 1 && isalpha((unsigned char)*x) &&
	    isalpha((unsigned char)*y)) {
		alpha = 1;
		lo = *x;
		hi = *y;
		pad = 0;
	} else if (br_int(x, xn) && br_int(y, yn)) {
		if (!br_long(x, xn, &lo) || !br_long(y, yn, &hi))
			return 0;
		pad = br_width(x, xn) > br_width(y, yn) ? br_width(x, xn) :
			br_width(y, yn);
		if (pad && (int)xn > pad)
			pad = (int)xn;
		if (pad && (int)yn > pad)
			pad = (int)yn;
	} else {
		return 0;
	}
	span = lo <= hi ? (unsigned long)hi - (unsigned long)lo :
			  (unsigned long)lo - (unsigned long)hi;
	cnt = span / (unsigned long)step;
	for (i = 0; i <= cnt; i++) {
		str o, num;
		int k;

		v = (long)(lo <= hi ? (unsigned long)lo + i * (unsigned long)step :
			   (unsigned long)lo - i * (unsigned long)step);

		s_init(&o);
		if (alpha) {
			s_ch(&o, (int)v);
		} else {
			s_init(&num);
			s_fmt(&num, "%lu", v < 0 ? 0UL - (unsigned long)v :
			      (unsigned long)v);
			if (v < 0)
				s_ch(&o, '-');
			for (k = pad - (int)num.n - (v < 0); k > 0; k--)
				s_ch(&o, '0');
			s_add(&o, num.p, num.n);
			s_free(&num);
		}
		v_add(out, ar_dup(s->xa, o.p ? o.p : "", o.n));
		s_free(&o);
	}
	return 1;
}

/* Expand the first brace group in a word, returning how many words resulted. */
int br_split(sh *s, word *w, vec *out)
{
	part *p;
	size_t i, j, k, d, last;
	vec *alts;
	str nt;
	int made = 0;

	for (p = w->p; p; p = p->nx) {
		if (p->k != P_TXT || p->q || p->n < 3)
			continue;
		for (i = 0; i + 2 < p->n; i++) {
			if (p->t[i] != '{')
				continue;
			d = 1;
			for (j = i + 1; j < p->n; j++) {
				if (p->t[j] == '{')
					d++;
				else if (p->t[j] == '}' && --d == 0)
					break;
			}
			if (j >= p->n)
				continue;
			alts = vb_get(s);
			d = 0;
			last = i + 1;
			for (k = i + 1; k < j; k++) {
				if (p->t[k] == '{')
					d++;
				else if (p->t[k] == '}')
					d--;
				else if (p->t[k] == ',' && !d) {
					v_add(alts, ar_dup(s->xa, p->t + last,
							   k - last));
					last = k + 1;
				}
			}
			if (alts->n)
				v_add(alts, ar_dup(s->xa, p->t + last, j - last));
			else if (!br_range(s, p->t + i + 1, j - i - 1, alts)) {
				vb_put(s, alts);
				continue;
			}
			for (k = 0; k < alts->n; k++) {
				s_init(&nt);
				s_add(&nt, p->t, i);
				s_cat(&nt, (char *)alts->p[k]);
				s_add(&nt, p->t + j + 1, p->n - j - 1);
				v_add(out, br_make(s, w, p, nt.p ? nt.p : "",
						   nt.n));
				s_free(&nt);
				made++;
			}
			vb_put(s, alts);
			return made;
		}
	}
	return 0;
}

/* Expand every brace group in a word. */
void br_expand(sh *s, word *w, vec *out)
{
	vec *todo, *next;
	part *p;
	size_t i;
	int again = 1, seen = 0;

	for (p = w->p; p && !seen; p = p->nx)
		if (p->k == P_TXT && !p->q && memchr(p->t, '{', p->n))
			seen = 1;
	if (!seen) {
		v_add(out, w);
		return;
	}
	todo = vb_get(s);
	v_add(todo, w);
	while (again) {
		again = 0;
		next = vb_get(s);
		for (i = 0; i < todo->n; i++) {
			if (br_split(s, (word *)todo->p[i], next))
				again = 1;
			else
				v_add(next, todo->p[i]);
		}
		vb_put(s, todo);
		todo = next;
	}
	for (i = 0; i < todo->n; i++)
		v_add(out, todo->p[i]);
	vb_put(s, todo);
}

/* Bytes that stop a word being its own expansion: patterns, braces, IFS. */
const char w_meta[256] = {
	['*'] = 1, ['?'] = 1, ['['] = 1, ['('] = 1, ['~'] = 1, ['{'] = 1,
	[' '] = 1, ['\t'] = 1, ['\n'] = 1
};

/* True for a word that expands to exactly its own text, unchanged. */
int w_simple(word *w)
{
	part *p = w->p;
	size_t i;

	if (!p || p->nx || p->k != P_TXT || p->q || !p->n)
		return 0;
	for (i = 0; i < p->n; i++)
		if (w_meta[(unsigned char)p->t[i]])
			return 0;
	return 1;
}

/* True for a word that can be the target of :=, a name or name[sub]...
   The name and the bracket must be literal; the subscript need not be, so
   m[$i]["k"] is a target and $m is not. */
int w_bind(word *w)
{
	part *p = w ? w->p : 0;
	size_t i = 0;

	if (!p || p->k != P_TXT || p->q || !p->n)
		return 0;
	if (!isalpha((unsigned char)p->t[0]) && p->t[0] != '_')
		return 0;
	while (i < p->n && (isalnum((unsigned char)p->t[i]) || p->t[i] == '_'))
		i++;
	return i < p->n && p->t[i] == '[';
}

/* True for a word that literally starts with name= or name[sub]= or name+=. */
int w_assign(word *w)
{
	part *p = w ? w->p : 0;
	const char *t;
	size_t i = 0, n;

	if (!p || p->k != P_TXT || !p->n)
		return 0;
	t = p->t;
	n = p->n;
	if (!isalpha((unsigned char)t[0]) && t[0] != '_')
		return 0;
	while (i < n && (isalnum((unsigned char)t[i]) || t[i] == '_'))
		i++;
	if (i < n && t[i] == '[') {
		while (i < n && t[i] != ']')
			i++;
		if (i < n)
			i++;
	}
	if (i < n && t[i] == '+')
		i++;
	return i < n && t[i] == '=';
}

/* Expand one word of a list that is not a command's, braces first. */
void xwb(sh *s, word *w, vec *out)
{
	vec *bw = vb_get(s);
	size_t i;

	br_expand(s, w, bw);
	for (i = 0; i < bw->n; i++)
		xw(s, (word *)bw->p[i], out, 0);
	vb_put(s, bw);
}

/* Build a NULL terminated argv from a word list. */
char **xargv(sh *s, word *w, int *ac, char ***am)
{
	vec *o = vb_get(s);
	vec *om = 0;
	vec *bw;
	char **r, **q = 0;
	size_t i;
	int first = 1, decl = 0, plain = !sh_ifs(s);
	char *t;
	part *p;

	for (; w; w = w->nx) {
		int fl = decl && w_assign(w) ? HIBR_XONE | HIBR_XASG : 0;
		if (!fl && plain && w_simple(w)) {
			xout(s, o, om, w->p->t, 0, w->p->n);
		} else {
			bw = vb_get(s);
			br_expand(s, w, bw);
			for (i = 0; i < bw->n; i++)
				xwm(s, (word *)bw->p[i], o, fl, om);
			vb_put(s, bw);
		}
		if (first) {
			first = 0;
			if (o->n) {
				char *c0 = (char *)o->p[0];
				int k = bi_argk(c0);

				if (k & 2) {
					lg(HIBR_LDBG, "%s takes assignments, "
					   "not words", c0);
					decl = 1;
				}
				if ((k & 1) || al_get(s, c0)) {
					lg(HIBR_LDBG, "%s reads argument "
					   "quoting, masking", c0);
					om = vb_get(s);
				}
				if ((k & 8) && !om && w->nx && w->nx->nx &&
				    (t = w_lit(w->nx)) && t[0] == '-' &&
				    t[1] == 'v' && !t[2] && (p = w->nx->nx->p) &&
				    p->k == P_TXT && !p->q &&
				    memchr(p->t, '[', p->n))
					om = vb_get(s);
			}
		}
		if (om)
			xpad(o, om);
	}
	if (om && om->n != o->n) {
		lg(HIBR_LDBG, "argv mask desync (%lu of %lu), dropping",
		   (unsigned long)om->n, (unsigned long)o->n);
		vb_put(s, om);
		om = 0;
	}
	r = ar_alloc(s->xa, (o->n + 1) * sizeof *r);
	if (om)
		q = ar_alloc(s->xa, (o->n + 1) * sizeof *q);
	for (i = 0; i < o->n; i++) {
		r[i] = (char *)o->p[i];
		if (q)
			q[i] = (char *)om->p[i];
	}
	r[o->n] = 0;
	*ac = (int)o->n;
	if (am)
		*am = q;
	if (om)
		vb_put(s, om);
	vb_put(s, o);
	return r;
}

struct ax { sh *s; const char *p; int depth, bad, skip, hasq; };

long ax_comma(struct ax *a);
long ax_assign(struct ax *a);
long ax_un(struct ax *a);
long ax_bin(struct ax *a, int mp);

/* Skip arithmetic whitespace. */
void ax_ws(struct ax *a)
{
	while (*a->p == ' ' || *a->p == '\t' || *a->p == '\n')
		a->p++;
}

/* Report an arithmetic error once. */
void ax_err(struct ax *a, const char *m)
{
	if (!a->bad && !a->skip)
		lg(HIBR_LERR, "arithmetic: %s near '%.20s'", m, a->p);
	a->bad = 1;
}


/* Drop the quotes from a subscript, marking what they made literal.
   Arithmetic sees the quote characters as ordinary text, so without this
   a["k"] would look for a key spelt with its quotes still on. */
char *ax_unq(struct ax *a, const char *nm, char **mk)
{
	size_t n = strlen(nm), i, j = 0;
	char *w = ar_alloc(a->s->xa, n + 1);
	char *m = ar_alloc(a->s->xa, n + 1);
	int q = 0;

	for (i = 0; i < n; i++) {
		if (!q && (nm[i] == '"' || nm[i] == '\'')) {
			q = nm[i];
			continue;
		}
		if (q && nm[i] == q) {
			q = 0;
			continue;
		}
		m[j] = q ? 1 : 0;
		w[j++] = nm[i];
	}
	w[j] = 0;
	m[j] = 0;
	*mk = m;
	return w;
}

/* Split name[i][j]... the one way everything else splits it.  The caller has
   already established there is a subscript: a plain name must not reach the
   vec pool at all, since every arithmetic read of one would pay for it. */
void ax_path(struct ax *a, const char *nm, char **base, vec *ks)
{
	char *w, *mk = 0, *ke;

	if (strpbrk(nm, "\"'"))
		w = ax_unq(a, nm, &mk);
	else
		w = ar_dup(a->s->xa, nm, strlen(nm));
	bi_keys(a->s, w, mk, ks, &ke);
	*base = w;
}

/* Evaluate a nested expression, carrying the recursion bound with it. */
long ax_sub(struct ax *a, const char *src)
{
	struct ax b;
	long v;

	if (a->depth >= HIBR_AXDEPTH) {
		ax_err(a, "expression nests too deeply");
		return 0;
	}
	b.s = a->s;
	b.p = src;
	b.depth = a->depth + 1;
	b.bad = 0;
	b.skip = a->skip;
	b.hasq = ax_hasasg(src);
	v = ax_comma(&b);
	ax_ws(&b);
	if (*b.p && !b.bad)
		ax_err(&b, "unexpected text");
	if (b.bad)
		a->bad = 1;
	return v;
}

/* A number too big for a long, wrapped as bash's is rather than held at the
   limit strtol gives: only asked when strtol answers that limit. */
long ax_big(const char *p, const char *e)
{
	unsigned long u = 0, b = 10;

	while (*p == ' ' || *p == '\t' || *p == '\n')
		p++;
	if (*p == '+')
		p++;
	if (p[0] == '0' && (p[1] == 'x' || p[1] == 'X')) {
		b = 16;
		p += 2;
	} else if (*p == '0') {
		b = 8;
	}
	for (; p < e; p++)
		u = u * b + (unsigned long)(isdigit((unsigned char)*p) ?
					    *p - '0' : (*p | 32) - 'a' + 10);
	return (long)u;
}

/* A variable's value is itself an expression, which is what makes
   x="3 * (4 + 5)"; echo $((x)) print 27 rather than 3. */
long ax_val(struct ax *a, const char *t)
{
	char *e;
	long v;

	if (!t || !*t)
		return 0;
	v = strtol(t, &e, 0);
	if (v == LONG_MAX)
		v = ax_big(t, e);
	while (*e == ' ' || *e == '\t' || *e == '\n')
		e++;
	if (!*e)
		return v;
	lg(HIBR_LTRC, "arithmetic re-reads '%s' as an expression", t);
	return ax_sub(a, t);
}

/* Read a variable's numeric value. */
long ax_get(struct ax *a, const char *nm)
{
	const char *t;
	char *base;
	vec *ks;

	if (strchr(nm, '[')) {
		ks = vb_get(a->s);
		ax_path(a, nm, &base, ks);
		t = xgetk(a->s, base, (char **)ks->p, (int)ks->n);
		vb_put(a->s, ks);
		lg(HIBR_LTRC, "arithmetic read %s as '%s'", nm, t ? t : "");
		return ax_val(a, t);
	}
	t = nm[1] ? hibr_get(a->s, nm) : xval(a->s, nm);
	if (!t && nm[1])
		t = xval(a->s, nm);
	if (!t && a->s->uset && !a->skip) {
		xunset(a->s, nm);
		a->bad = 1;
	}
	return ax_val(a, t);
}

/* Store a numeric value, unless this branch is not being evaluated. */
void ax_set(struct ax *a, const char *nm, long v)
{
	char *base;
	vec *ks;

	if (a->skip || a->bad)
		return;
	if (strchr(nm, '[')) {
		ks = vb_get(a->s);
		ax_path(a, nm, &base, ks);
		hibr_setp(a->s, base, (char **)ks->p, (int)ks->n,
			  xnum(a->s, v));
		vb_put(a->s, ks);
		lg(HIBR_LTRC, "arithmetic wrote %s as %ld", nm, v);
		return;
	}
	hibr_set(a->s, nm, xnum(a->s, v), 0);
}

/* Read an identifier at the cursor. */
int ax_name(struct ax *a, str *nm)
{
	const char *b = a->p;
	int d;

	if (!(isalpha((unsigned char)*a->p) || *a->p == '_'))
		return 0;
	while (isalnum((unsigned char)*a->p) || *a->p == '_')
		a->p++;
	while (*a->p == '[') {
		for (d = 1, a->p++; *a->p && d; a->p++) {
			if (*a->p == '\\' && a->p[1])
				a->p++;
			else if (*a->p == '\'' || *a->p == '"')
				a->p = ax_qend(a->p);
			else if (*a->p == '[')
				d++;
			else if (*a->p == ']')
				d--;
		}
		if (d) {
			ax_err(a, "expected ] after subscript");
			return 0;
		}
	}
	s_add(nm, b, (size_t)(a->p - b));
	return 1;
}

/* The closing quote of the quoted run opening at p, or the last byte when
   it never closes, so a subscript's ] inside quotes is key text. */
const char *ax_qend(const char *p)
{
	const char *e = strchr(p + 1, *p);

	return e ? e : p + strlen(p) - 1;
}

/* Value of one digit in a base, using bash's alphabet above ten. */
int ax_digit(int c, long base, long *out)
{
	long v;

	if (isdigit(c))
		v = c - '0';
	else if (islower(c))
		v = c - 'a' + 10;
	else if (isupper(c))
		v = base > 36 ? c - 'A' + 36 : c - 'A' + 10;
	else if (c == '@')
		v = 62;
	else if (c == '_')
		v = 63;
	else
		return 0;
	if (v >= base)
		return 0;
	*out = v;
	return 1;
}

/* Parse a primary: number, variable with optional postfix step, or group. */
long ax_prim(struct ax *a)
{
	long v = 0;
	str *nm;

	ax_ws(a);
	if (*a->p == '(') {
		if (++a->depth > HIBR_AXDEPTH) {
			ax_err(a, "nested too deeply");
			while (*a->p)
				a->p++;
			return 0;
		}
		a->p++;
		v = ax_comma(a);
		a->depth--;
		ax_ws(a);
		if (*a->p == ')')
			a->p++;
		else
			ax_err(a, "expected )");
		return v;
	}
	if (isdigit((unsigned char)*a->p)) {
		char *e;
		long base = strtol(a->p, &e, 10), d;
		if (*e == '#') {
			if (base < 2 || base > 64) {
				ax_err(a, "base must be between 2 and 64");
				return 0;
			}
			a->p = e + 1;
			if (!ax_digit((unsigned char)*a->p, base, &d)) {
				ax_err(a, "no digits after the base");
				return 0;
			}
			for (v = 0; ax_digit((unsigned char)*a->p, base, &d);
			     a->p++)
				v = v * base + d;
			return v;
		}
		v = strtol(a->p, &e, 0);
		if (v == LONG_MAX)
			v = ax_big(a->p, e);
		a->p = e;
		return v;
	}
	if (isalpha((unsigned char)*a->p) || *a->p == '_') {
		nm = sb_get(a->s);
		if (ax_name(a, nm)) {
			v = ax_get(a, nm->p);
			ax_ws(a);
			if ((a->p[0] == '+' && a->p[1] == '+') ||
			    (a->p[0] == '-' && a->p[1] == '-')) {
				ax_set(a, nm->p, a->p[0] == '+' ? v + 1 : v - 1);
				a->p += 2;
			}
			sb_put(a->s, nm);
			return v;
		}
		sb_put(a->s, nm);
		return 0;
	}
	ax_err(a, "syntax error");
	return 0;
}

/* The operand of a prefix operator, counted against HIBR_AXDEPTH so a long
   chain of them is an error rather than a stack overflow (Gitea #428). */
long ax_unop(struct ax *a)
{
	long v;

	if (++a->depth > HIBR_AXDEPTH) {
		ax_err(a, "nested too deeply");
		while (*a->p)
			a->p++;
		a->depth--;
		return 0;
	}
	v = ax_un(a);
	a->depth--;
	return v;
}

/* Parse a unary expression, including prefix increment and decrement. */
long ax_un(struct ax *a)
{
	str *nm;
	long v;

	ax_ws(a);
	if ((a->p[0] == '+' && a->p[1] == '+') || (a->p[0] == '-' && a->p[1] == '-')) {
		int up = a->p[0] == '+';
		a->p += 2;
		ax_ws(a);
		nm = sb_get(a->s);
		if (!ax_name(a, nm)) {
			ax_err(a, "++ and -- need a variable");
			sb_put(a->s, nm);
			return 0;
		}
		v = ax_get(a, nm->p) + (up ? 1 : -1);
		ax_set(a, nm->p, v);
		sb_put(a->s, nm);
		return v;
	}
	if (*a->p == '-') {
		a->p++;
		return (long)(0UL - (unsigned long)ax_unop(a));
	}
	if (*a->p == '+') {
		a->p++;
		return ax_unop(a);
	}
	if (*a->p == '!') {
		a->p++;
		return !ax_unop(a);
	}
	if (*a->p == '~') {
		a->p++;
		return ~ax_unop(a);
	}
	return ax_prim(a);
}

const int ax_pr[] = { 1, 2, 3, 4, 5, 6, 6, 9, 9, 7, 7, 7, 7, 10, 10, 11, 11, 11, 12 };
const int ax_ln[] = { 2, 2, 1, 1, 1, 2, 2, 2, 2, 2, 2, 1, 1, 1, 1, 1, 1, 1, 2 };

/* Identify the longest binary operator at the cursor. */
int ax_op(struct ax *a, int *pr, int *ln)
{
	int best = -1;
	size_t bl;
	char c = *a->p, d;

	if (!c)
		return -1;
	d = a->p[1];
	switch (c) {
	case '|': best = d == '|' ? 0 : 2; break;
	case '&': best = d == '&' ? 1 : 4; break;
	case '^': best = 3; break;
	case '=': best = d == '=' ? 5 : -1; break;
	case '!': best = d == '=' ? 6 : -1; break;
	case '<': best = d == '<' ? 7 : d == '=' ? 9 : 11; break;
	case '>': best = d == '>' ? 8 : d == '=' ? 10 : 12; break;
	case '+': best = 13; break;
	case '-': best = 14; break;
	case '*': best = d == '*' ? 18 : 15; break;
	case '/': best = 16; break;
	case '%': best = 17; break;
	}
	if (best < 0)
		return -1;
	bl = (size_t)ax_ln[best];
	if (a->p[bl] == '=' && best != 5 && best != 6 && best != 9 && best != 10)
		return -1;
	*pr = ax_pr[best];
	*ln = (int)bl;
	return best;
}

/* Apply a binary arithmetic operator. */
long ax_do(struct ax *a, int op, long l, long r)
{
	if (a->skip)
		return 0;
	switch (op) {
	case 0: return l || r;
	case 1: return l && r;
	case 2: return l | r;
	case 3: return l ^ r;
	case 4: return l & r;
	case 5: return l == r;
	case 6: return l != r;
	case 7: return (long)((unsigned long)l << (r & 63));
	case 8: return l >> (r & 63);
	case 9: return l <= r;
	case 10: return l >= r;
	case 11: return l < r;
	case 12: return l > r;
	case 13: return (long)((unsigned long)l + (unsigned long)r);
	case 14: return (long)((unsigned long)l - (unsigned long)r);
	case 15: return (long)((unsigned long)l * (unsigned long)r);
	case 16:
	case 17:
		if (!r) {
			ax_err(a, "division by zero");
			return 0;
		}
		if (r == -1)
			return op == 16 ? (long)(0UL - (unsigned long)l) : 0;
		return op == 16 ? l / r : l % r;
	case 18: {
		unsigned long acc = 1, base = (unsigned long)l;
		if (r < 0) {
			ax_err(a, "negative exponent");
			return 0;
		}
		while (r > 0) {
			if (r & 1)
				acc *= base;
			base *= base;
			r >>= 1;
		}
		return (long)acc;
	}
	}
	return 0;
}

/* Parse a binary expression by precedence climbing, short-circuiting && and ||. */
long ax_bin(struct ax *a, int mp)
{
	long l = ax_un(a), r;
	int op, pr, ln;

	for (;;) {
		ax_ws(a);
		op = ax_op(a, &pr, &ln);
		if (op < 0 || pr < mp)
			break;
		a->p += ln;
		if ((op == 0 && l) || (op == 1 && !l)) {
			a->skip++;
			ax_bin(a, pr + 1);
			a->skip--;
			l = op == 0;
			continue;
		}
		r = ax_bin(a, op == 18 ? pr : pr + 1);
		l = ax_do(a, op, l, r);
	}
	return l;
}

/* Parse a conditional expression. */
long ax_tern(struct ax *a)
{
	long c = ax_bin(a, 1), t, f;

	ax_ws(a);
	if (*a->p != '?')
		return c;
	a->p++;
	if (!c)
		a->skip++;
	t = ax_assign(a);
	if (!c)
		a->skip--;
	ax_ws(a);
	if (*a->p != ':') {
		ax_err(a, "expected : in ?:");
		return 0;
	}
	a->p++;
	if (c)
		a->skip++;
	f = ax_assign(a);
	if (c)
		a->skip--;
	return c ? t : f;
}

const char *ax_as[] = { "<<=", ">>=", "**=", "+=", "-=", "*=", "/=", "%=",
			"&=", "|=", "^=", "=", 0 };
const int ax_asop[] = { 7, 8, 18, 13, 14, 15, 16, 17, 4, 2, 3, -1 };

/* Parse an assignment, falling back to a conditional expression. */
long ax_assign(struct ax *a)
{
	const char *save;
	str *nm;
	long v, r;
	int i;
	size_t n;

	ax_ws(a);
	save = a->p;
	if (!a->hasq || !(isalpha((unsigned char)*a->p) || *a->p == '_'))
		return ax_tern(a);
	nm = sb_get(a->s);
	if (ax_name(a, nm)) {
		ax_ws(a);
		for (i = 0; ax_as[i]; i++) {
			n = strlen(ax_as[i]);
			if (strncmp(a->p, ax_as[i], n))
				continue;
			if (ax_asop[i] < 0 && a->p[1] == '=')
				break;
			a->p += n;
			r = ax_assign(a);
			v = ax_asop[i] < 0 ? r : ax_do(a, ax_asop[i], ax_get(a, nm->p), r);
			ax_set(a, nm->p, v);
			sb_put(a->s, nm);
			return v;
		}
	}
	sb_put(a->s, nm);
	a->p = save;
	return ax_tern(a);
}

/* Parse a comma separated sequence, yielding the last value. */
long ax_comma(struct ax *a)
{
	long v = ax_assign(a);

	for (;;) {
		ax_ws(a);
		if (*a->p != ',')
			return v;
		a->p++;
		v = ax_assign(a);
	}
}

/* Whether an expression may assign: an = that is not part of ==, !=, <= or >=, so a comparison is not parsed twice (Gitea #443). */
int ax_hasasg(const char *t)
{
	const char *e;

	for (e = strchr(t, '='); e; e = strchr(e + 1, '=')) {
		if (e[1] == '=') {
			e++;
			continue;
		}
		if (e > t && (e[-1] == '!' || e[-1] == '<' || e[-1] == '>') &&
		    !(e - t > 1 && e[-2] == e[-1]))
			continue;
		return 1;
	}
	return 0;
}

/* Evaluate an arithmetic expression string. */
long ax_run(sh *s, const char *src)
{
	struct ax a;
	long v;

	a.s = s;
	a.p = src;
	a.depth = 0;
	a.bad = 0;
	a.skip = 0;
	a.hasq = ax_hasasg(src);
	v = ax_comma(&a);
	ax_ws(&a);
	if (*a.p && !a.bad)
		ax_err(&a, "unexpected text");
	if (a.bad)
		s->xerr = 2;
	return a.bad ? 0 : v;
}

/* Put quotes back around the quoted runs inside a subscript, so the evaluator reads m["key"] as a literal key. */
char *ax_requote(sh *s, const char *t, const char *mk)
{
	size_t i, n = strlen(t);
	int d = 0, in;
	str o;
	char *r;

	if (!mk || !strchr(t, '['))
		return (char *)t;
	s_init(&o);
	for (i = 0; i < n;) {
		if (mk[i] && d > 0) {
			in = 0;
			for (; i < n && mk[i]; i++) {
				if (t[i] == '\'') {
					if (in)
						s_ch(&o, '\'');
					s_cat(&o, "\"'\"");
					in = 0;
					continue;
				}
				if (!in)
					s_ch(&o, '\'');
				in = 1;
				s_ch(&o, t[i]);
			}
			if (in)
				s_ch(&o, '\'');
			continue;
		}
		if (!mk[i] && t[i] == '[')
			d++;
		else if (!mk[i] && t[i] == ']' && d > 0)
			d--;
		s_ch(&o, t[i++]);
	}
	r = ar_dup(s->xa, o.p ? o.p : "", o.n);
	s_free(&o);
	lg(HIBR_LTRC, "arithmetic keeps its quoted keys: %s", r);
	return r;
}

/* Expand and evaluate arithmetic whose text holds a quoted key: the quotes go back around each key. */
long ax_textq(sh *s, const char *t)
{
	amark m = ar_mark(s->xa);
	lex l;
	word *w;
	long v;
	char *e = 0, *mk = 0;

	lx_init(&l, s, t);
	l.a = s->xa;
	l.nb = 1;
	w = lx_word(&l, 0);
	if (w)
		e = xone_fq(s, w, &mk, HIBR_XONE | HIBR_XNOTIL);
	v = ax_run(s, ax_requote(s, e ? e : "", mk));
	ar_rel(s->xa, m);
	return v;
}

/* Expand then evaluate an arithmetic part's text; what it needs is decided on first use and kept in op: AX_EMPTY for blank text, which is 0 as in bash, AX_RAW for text with nothing to expand, which is evaluated as it stands (Gitea #443), AX_QKEY for a quoted key, AX_PLAIN for the rest. */
long ax_text(sh *s, part *p)
{
	amark m;
	lex l;
	word *w;
	long v;
	vec *o;

	if (p->op == AX_RAW) {
		m = ar_mark(s->xa);
		v = ax_run(s, p->t);
		ar_rel(s->xa, m);
		return v;
	}
	if (p->op == AX_EMPTY)
		return 0;
	if (p->op != AX_PLAIN) {
		if (!p->op && !p->t[strspn(p->t, " \t\n")]) {
			p->op = AX_EMPTY;
			return 0;
		}
		if (!p->op && !strpbrk(p->t, "$`'\"\\")) {
			p->op = AX_RAW;
			return ax_text(s, p);
		}
		if (!p->op && !(memchr(p->t, '[', p->n) && strpbrk(p->t, "\"'")))
			p->op = AX_PLAIN;
		else {
			p->op = AX_QKEY;
			return ax_textq(s, p->t);
		}
	}
	m = ar_mark(s->xa);
	lx_init(&l, s, p->t);
	l.a = s->xa;
	l.nb = 1;
	w = lx_word(&l, 0);
	o = vb_get(s);
	if (w)
		xw(s, w, o, HIBR_XONE | HIBR_XNOTIL);
	v = ax_run(s, o->n ? (char *)o->p[0] : "");
	vb_put(s, o);
	ar_rel(s->xa, m);
	return v;
}
