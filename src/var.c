#include "pri.h"
#include <stdlib.h>
#include <ctype.h>
#include <string.h>
#include <time.h>

extern char **environ;

int v_refused;

/* FNV-1a hash of a variable name. */
unsigned vh(const char *k)
{
	unsigned h = 2166136261u;

	while (*k) {
		h ^= (unsigned char)*k++;
		h *= 16777619u;
	}
	return h;
}

/* Locate a variable record or NULL. */
var *v_find(sh *s, const char *k)
{
	var *v;

	if (!s->tab)
		return 0;
	for (v = s->tab[vh(k) & (s->tsz - 1)]; v; v = v->nx)
		if (!strcmp(v->k, k))
			return v;
	if (k[0] == 'P' && ex_psn && !ex_psmaking && !strcmp(k, "PIPESTATUS"))
		return ex_psmake(s);
	if (k[0] == 'F' && ex_fnfns && !ex_fnmaking && !strcmp(k, "FUNCNAME"))
		return ex_fnmake(s);
	return 0;
}

/* Grow and rehash the variable table. */
void v_grow(sh *s)
{
	size_t ns = s->tsz ? s->tsz * 2 : HIBR_TAB0;
	var **nt = xm(ns * sizeof *nt);
	var *v, *n;
	size_t i;

	memset(nt, 0, ns * sizeof *nt);
	for (i = 0; i < s->tsz; i++)
		for (v = s->tab[i]; v; v = n) {
			unsigned b = vh(v->k) & (ns - 1);
			n = v->nx;
			v->nx = nt[b];
			nt[b] = v;
		}
	free(s->tab);
	s->tab = nt;
	s->tsz = ns;
	lg(HIBR_LDBG, "var table now %lu slots", (unsigned long)ns);
}

/* Who is asked before a watched variable (A_WATCH) is written: the varwatch
   module, when loaded. An event is 0 a write that changes it at key (NULL:
   the whole of it), 3 one that changes nothing, 1 an unset, 2 a variable
   created while a watched one waits to be declared again -- asked only while
   v_watchpend says one does. A nonzero answer refuses the write. */
int (*v_watchfn)(sh *s, const char *nm, const char *key, int ev);
int v_watchpend;
/* How many names waiting to be declared again fall at each low byte of their hash: a creation asks only where one does. */
unsigned short v_watchbits[256];

/* Ask the watcher about a write; a refusal fails the command as a readonly variable does. */
int v_watchask(sh *s, const char *nm, const char *key, int ev)
{
	if (!v_watchfn || !v_watchfn(s, nm, key, ev))
		return 0;
	s->st = 1;
	v_refused = 1;
	return 1;
}

/* A variable the shell keeps a copy of has been set or removed: IFS, FUNCNEST, HIBR_LOGLEVEL, which may refuse what it was given. Asked by its first letter, so any other name pays one comparison. */
int v_named(sh *s, const char *k)
{
	if (k[0] == 'P' && !strcmp(k, "PATH"))
		hsh_clear(s, 0);
	else if (k[0] == 'I' && !strcmp(k, "IFS"))
		s->ifsok = 0;
	else if (k[0] == 'F' && !strcmp(k, "FUNCNEST"))
		ex_fnok = 0;
	else if (k[0] == 'H' && k[1] == 'I') {
		if (!strcmp(k, "HIBR_MODULES"))
			m_ldmode = -1;
		else if (!strcmp(k, "HIBR_LOGLEVEL"))
			return v_loglevel(s);
	}
	return HIBR_OK;
}

/* Read a variable value or NULL. */
const char *hibr_get(sh *s, const char *k)
{
	var *v = v_find(s, k);
	int hop = 0;

	while (v && (v->at & A_REF) && v->v && *v->v && hop++ < 16) {
		if (strchr(v->v, '['))
			return bi_getk(s, v->v);
		v = v_find(s, v->v);
	}
	return v ? v->v : 0;
}

/* The declared type names, in the order their codes use. */
const char *v_tynames[] = { 0, "int", "num", "str", "path", "arr", "map",
			    "any", 0 };

/* The code for a declared type name, or zero when it is not one. */
unsigned v_tycode(const char *nm)
{
	unsigned i;

	for (i = 1; v_tynames[i]; i++)
		if (!strcmp(nm, v_tynames[i]))
			return i;
	return 0;
}

/* The declared type of a variable, or an empty string when it has none. */
const char *v_tyname(unsigned at)
{
	unsigned c = (at & A_TYMASK) >> A_TYSH;

	return c && v_tynames[c] ? v_tynames[c] : "";
}

/* Apply a variable's declared attributes to a value about to be stored. */
const char *v_coerce(sh *s, var *e, const char *v, str *tmp)
{
	const char *ty = v_tyname(e->at);

	if (e->at & (A_LOW | A_UPP)) {
		tmp->n = 0;
		u8cased(tmp, v, (e->at & A_UPP) != 0, 0);
		v = tmp->p ? tmp->p : "";
	}
	if (e->at & A_INT) {
		/* Evaluated before tmp is emptied: a case change above left
		   the text in tmp, and appending the number to it turned
		   `declare -iu x=5` into 55. */
		long n = ax_run(s, v);

		tmp->n = 0;
		s_num(tmp, n);
		lg(HIBR_LTRC, "%s takes %s as %s", e->k, v, tmp->p);
		return tmp->p;
	}
	if (*ty && !ty_ok(ty, v)) {
		lg(HIBR_LERR, "%s: declared %s, got '%s'", e->k, ty, v);
		v_refused = 2;
		return 0;
	}
	return v;
}

/* The value of IFS, looked up once and kept until it is assigned. */
const char *sh_ifs(sh *s)
{
	if (!s->ifsok) {
		s->ifsc = hibr_get(s, "IFS");
		if (s->ifsc && !strcmp(s->ifsc, " \t\n"))
			s->ifsc = 0;
		s->ifsok = 1;
	}
	return s->ifsc;
}

/* The level in force follows HIBR_LOGLEVEL as it is stored, -d and set -d included: a number is stored again as the name it stands for, anything else is refused and the name in force put back, and with no variable the level is warning. */
int v_loglevel(sh *s)
{
	const char *v = hibr_get(s, "HIBR_LOGLEVEL");
	int lv;

	if (!v) {
		hibr_lv = HIBR_LWRN;
		return HIBR_OK;
	}
	lv = lg_parse(v);
	if (lv < 0) {
		lg(HIBR_LERR, "HIBR_LOGLEVEL: %s is not a level: error, warning, info, debug, trace, or 0 to 4", v);
		hibr_set(s, "HIBR_LOGLEVEL", lg_name(hibr_lv), 0);
		v_refused = 1;
		return HIBR_FAIL;
	}
	hibr_lv = lv;
	if (strcmp(v, lg_name(lv)))
		hibr_set(s, "HIBR_LOGLEVEL", lg_name(lv), 0);
	return HIBR_OK;
}

/* Set the log level by name or number, as -d and set -d do, through HIBR_LOGLEVEL, the one setting. */
int v_setlevel(sh *s, const char *v)
{
	return hibr_set(s, "HIBR_LOGLEVEL", v, 0);
}

/* Seed RANDOM, restart SECONDS, ignore the EPOCH clocks and FUNCNAME: store none. */
int v_dyn(sh *s, const char *k, const char *v)
{
	if (!strcmp(k, "RANDOM")) {
		srand((unsigned)strtol(v, 0, 10));
		return 1;
	}
	if (!strcmp(k, "SECONDS")) {
		s->t0 = (long)time(0) - strtol(v, 0, 10);
		return 1;
	}
	if (!strcmp(k, "EPOCHSECONDS") || !strcmp(k, "EPOCHREALTIME")) {
		lg(HIBR_LDBG, "%s is a clock; the assignment is ignored", k);
		return 1;
	}
	if (!ex_fnmaking && !strcmp(k, "FUNCNAME")) {
		lg(HIBR_LDBG, "FUNCNAME is the call stack; the assignment is ignored");
		return 1;
	}
	return 0;
}

/* Names the shell itself fills in -- a result, a match, what read or
   getopts found, a caught failure -- which a function sets without its
   author ever having written an assignment. */
int v_shellvar(const char *k)
{
	static const char *nm[] = { "RET", "RET_RIGHT", "M", "REPLY", "OPTARG",
				    "OPTIND", "ERR", "ERRMSG", "ERRSTATUS", "CMD",
				    "REMOTE", "PIPESTATUS", "MAPFILE",
				    "BASH_REMATCH", "PWD", "OLDPWD", "_",
				    "HIBR_KITTYID", 0 };
	int i;

	for (i = 0; nm[i]; i++)
		if (!strcmp(k, nm[i]))
			return 1;
	return 0;
}

/* Whether strict vars refuses creating k here: in a function, from a file
   that asked, outside a declaration, and not a name the shell manages --
   nor a special parameter such as $!, which & sets.

   PWD and OLDPWD are the shell's own bookkeeping, set by cd and pushd, and
   leaving them off that list did not merely log: the refusal *fails* the
   cd, so `out=$(cd "$d" && thing)` short-circuits and comes back empty.
   Sheet evaluates every formula that way, so on a desktop whose session
   had no OLDPWD -- a fresh PAM one from the login screen has none -- every
   formula in the spreadsheet was empty, always, and only the log said why
   (Gitea #251). A script that calls cd is not creating a global.

   _ is the same class, found the same way (Gitea #281): `read -r k v _`
   is the idiomatic discard, and _ is normally inherited from the
   environment a parent shell exports it into -- a login-screen session's
   is cleared, so there the read was refused and failed. Task Manager read
   every process's uid that way, came back empty, and called them all
   root. */
int v_strict(sh *s, const char *k)
{
	if (!(s->sfl & SF_VAR) || s->decl || s->scope.n <= s->srcdep ||
	    !(isalpha((unsigned char)*k) || *k == '_') || v_shellvar(k) ||
	    asg_local(s, k))
		return 0;
	lg(HIBR_LERR, "%s:%u: %s is not declared -- local %s, or declare -g "
	   "%s (strict vars)", sh_where(s), s->ln, k, k, k);
	s->srefuse = 1;
	return 1;
}

/* Store a variable value, optionally marking it exported. */
int hibr_set(sh *s, const char *k, const char *v, int ex)
{
	return v_assign(s, k, v, ex, 0);
}

/* hibr_set, and for a script's own assignment (keep) the rule bash has for
   a name that holds an array: the value goes to element 0 and the rest
   stay, decided on the one lookup the assignment makes anyway (Gitea
   #461). The shell's own writes -- RET, a module's result -- replace. */
int v_assign(sh *s, const char *k, const char *v, int ex, int keep)
{
	var *e;
	unsigned b, h;
	char *nv;

	if ((k[0] == 'R' || k[0] == 'S' || k[0] == 'E' || k[0] == 'F') && v_dyn(s, k, v))
		return HIBR_OK;
	if ((s->sopt & O_ALLEXP) && !ex && (isalpha((unsigned char)*k) || *k == '_') &&
	    !v_shellvar(k))
		ex = 1;
	if (!s->tab || s->tn * 4 >= s->tsz * 3)
		v_grow(s);
	e = v_find(s, k);
	if (e) {
		str t;
		if (e->ro) {
			lg(HIBR_LERR, "%s: readonly variable", k);
			s->st = 1;
			v_refused = 1;
			return HIBR_FAIL;
		}
		if (e->at & A_REF) {
			int hop = 0;

			while (e && (e->at & A_REF) && e->v && *e->v) {
				if (++hop > 16) {
					lg(HIBR_LERR, "%s: circular name reference", k);
					s->st = 1;
					return HIBR_FAIL;
				}
				k = e->v;
				e = v_find(s, k);
			}
			if (e && (e->at & A_REF)) {
				nv = xs(v);
				free(e->v);
				e->v = nv;
				return HIBR_OK;
			}
			if (strchr(k, '[')) {
				int rc;

				lg(HIBR_LDBG, "the reference names an element, %s: that is set", k);
				nv = xs(k);
				rc = bi_setk(s, nv, 0, v);
				free(nv);
				return rc;
			}
			return v_assign(s, k, v, ex, keep);
		}
		if (keep && (e->am || e->map)) {
			char *k0 = "0";

			lg(HIBR_LDBG, "%s is an array: the assignment sets element 0, as in bash", k);
			v_setp(s, k, &k0, 1, v);
			return HIBR_OK;
		}
		s_init(&t);
		v = v_coerce(s, e, v, &t);
		if (!v) {
			s_free(&t);
			s->st = 1;
			return HIBR_FAIL;
		}
		if ((e->at & A_WATCH) &&
		    v_watchask(s, k, 0, !e->map && !e->am && e->v && !strcmp(e->v, v) ? 3 : 0)) {
			s_free(&t);
			return HIBR_FAIL;
		}
		nv = xs(v);
		v_free_el(e);
		e->am = 0;
		free(e->v);
		e->v = nv;
		if (ex)
			e->ex = 1;
		if (e->ex)
			setenv(k, e->v, 1);
		s_free(&t);
		return v_named(s, k);
	}
	if (s->sfl && v_strict(s, k)) {
		s->st = 1;
		return HIBR_FAIL;
	}
	e = xm(sizeof *e);
	memset(e, 0, sizeof *e);
	e->k = xs(k);
	e->v = xs(v);
	e->ex = ex ? 1 : 0;
	if (e->ex)
		setenv(k, e->v, 1);
	h = vh(k);
	b = h & (s->tsz - 1);
	e->nx = s->tab[b];
	s->tab[b] = e;
	s->tn++;
	if (v_watchpend && v_watchbits[h & 255] && v_watchfn)
		v_watchfn(s, k, 0, 2);
	return v_named(s, k);
}

/* Append to a plain scalar where it stands: 1 when done, 0 for one an assignment has more to do for (readonly, typed, watched, a reference, an array, a name the shell computes), which goes the usual way. That way copied the whole text twice for every piece, and past 128 kB had its memory from the system afresh each time. */
int v_append(sh *s, const char *k, const char *add)
{
	size_t n, m;
	var *e;

	if (!strcmp(k, "RANDOM") || !strcmp(k, "SECONDS") || !strncmp(k, "EPOCH", 5) ||
	    !strncmp(k, "FUNC", 4) || !strncmp(k, "HIBR_", 5) || (s->sopt & O_ALLEXP) || !s->tab)
		return 0;
	e = v_find(s, k);
	if (!e || !e->v || e->ro || e->at || e->ty || e->am || e->map || e->ex)
		return 0;
	n = strlen(e->v);
	m = strlen(add);
	e->v = xr(e->v, n + m + 1);
	memcpy(e->v + n, add, m + 1);
	return v_named(s, k) == HIBR_OK;
}

/* Remove a variable. */
void v_del(sh *s, const char *k)
{
	var **pp;
	var *v;

	if (!s->tab)
		return;
	pp = &s->tab[vh(k) & (s->tsz - 1)];
	while ((v = *pp)) {
		if (!strcmp(v->k, k)) {
			if ((v->at & A_WATCH) && v_watchask(s, k, 0, 1))
				return;
			*pp = v->nx;
			v_named(s, k);
			if (v->ex)
				unsetenv(k);
			v_free_el(v);
			free(v->k);
			free(v->v);
			free(v);
			s->tn--;
			return;
		}
		pp = &v->nx;
	}
}

/* Lift a variable out of the table whole -- value, map, type and flags --
   so a local can shadow it and v_back can put it back exactly.  Copying the
   scalar instead lost every array a local of the same name ever hid.  The
   environment is left alone: until the local is given a value, a child
   still sees the outer one, as it does in bash. */
var *v_take(sh *s, const char *k)
{
	var **pp;
	var *v;

	if (!s->tab)
		return 0;
	pp = &s->tab[vh(k) & (s->tsz - 1)];
	while ((v = *pp)) {
		if (!strcmp(v->k, k)) {
			*pp = v->nx;
			v->nx = 0;
			s->tn--;
			v_named(s, k);
			return v;
		}
		pp = &v->nx;
	}
	return 0;
}

/* Put back a variable v_take lifted out, replacing whatever has the name. */
void v_back(sh *s, var *v)
{
	unsigned b;

	v_del(s, v->k);
	if (!s->tab || s->tn * 4 >= s->tsz * 3)
		v_grow(s);
	b = vh(v->k) & (s->tsz - 1);
	v->nx = s->tab[b];
	s->tab[b] = v;
	s->tn++;
	if (v->ex && v->v)
		setenv(v->k, v->v, 1);
	v_named(s, v->k);
}

/* Import the process environment into the variable table. */
void v_env(sh *s)
{
	char **e;
	char *q;
	size_t n;
	char *k;

	for (e = environ; e && *e; e++) {
		q = strchr(*e, '=');
		if (!q)
			continue;
		n = (size_t)(q - *e);
		k = xm(n + 1);
		memcpy(k, *e, n);
		k[n] = 0;
		hibr_set(s, k, q + 1, 1);
		free(k);
	}
	lg(HIBR_LDBG, "imported %lu environment entries", (unsigned long)s->tn);
}

/* Collect the names of every set variable starting with a prefix. */
void v_names(sh *s, const char *pre, vec *out)
{
	size_t i, n = strlen(pre);
	var *v;

	for (i = 0; i < s->tsz; i++)
		for (v = s->tab[i]; v; v = v->nx)
			if (!strncmp(v->k, pre, n))
				v_add(out, xs(v->k));
	lg(HIBR_LTRC, "%lu names start with '%s'", (unsigned long)out->n,
	   pre);
}

/* Where a command's own environment entries give a name, or -1. */
int v_envat(vec *extra, const char *k)
{
	size_t i, n = strlen(k);
	const char *e;

	for (i = 0; i < extra->n; i++) {
		e = (const char *)extra->p[i];
		if (!strncmp(e, k, n) && e[n] == '=')
			return (int)i;
	}
	return -1;
}

/* Build a NULL terminated envp from exported variables plus extras. */
char **v_envp(sh *s, vec *extra)
{
	vec o = { 0, 0, 0 };
	size_t i;
	var *v;
	char **r;
	str b;

	for (i = 0; i < s->tsz; i++)
		for (v = s->tab[i]; v; v = v->nx) {
			if (!v->ex)
				continue;
			if (extra && v_envat(extra, v->k) >= 0) {
				lg(HIBR_LTRC, "%s overridden for this command",
				   v->k);
				continue;
			}
			s_init(&b);
			s_cat(&b, v->k);
			s_ch(&b, '=');
			s_cat(&b, v->v);
			v_add(&o, b.p);
		}
	if (extra)
		for (i = 0; i < extra->n; i++)
			if (strchr((char *)extra->p[i], '='))
				v_add(&o, xs((char *)extra->p[i]));
	v_add(&o, 0);
	r = (char **)o.p;
	return r;
}

/* Replace the positional parameters. */
void v_pos(sh *s, int ac, char **av)
{
	char **n = xm(((size_t)ac + 1) * sizeof *n);
	int i;

	for (i = 0; i < ac; i++)
		n[i] = xs(av[i]);
	n[ac] = 0;
	if (s->avo && s->av) {
		for (i = 0; i < s->ac; i++)
			free(s->av[i]);
		free(s->av);
	}
	s->av = n;
	s->ac = ac;
	s->avo = 1;
}

/* A map is a list, so a lookup walked it and an append walked it twice --
   5000 inserts took 155 ms and 20,000 took 2.7 s (Gitea #73). Past
   HIBR_MPHASH entries a chain keeps an index, and every chain keeps its own
   tail, both in its first entry: mp_find and mp_add are the only two
   callers that have to know, and nothing above them changed.

   The rules every path that changes a chain must keep: the head holds tl and
   ix; removing an entry takes it out of the index (a tombstone) and moves tl
   and ix to the new head when the head itself goes; and anything that frees
   or rebuilds a chain frees the index. mp_free, v_delp, m_clone and v_copyp
   are those paths. */

/* An index sized to hold n entries at three quarters load: a slot is eight
   bytes, so half load would cost 26 bytes an entry on top of the 16 the
   record grew, and memory is this project's first priority. At 0.75 the
   average probe is still under two. */
mix *mp_ixnew(size_t n)
{
	size_t cap = 32;
	mix *x;

	while (cap < n + n / 2)
		cap *= 2;
	x = xm(sizeof *x + cap * sizeof(ent *));
	memset(x, 0, sizeof *x + cap * sizeof(ent *));
	x->cap = cap;
	x->next = -1;
	return x;
}

/* The number a key made of digits alone is, or -1 for any other and for one too long to be certain of; *odd is set for one written with a leading zero, since 010 and 10 are two keys and one number. */
long mp_num(const char *k, int *odd)
{
	const char *p = k;
	long v = 0;

	while (*p == '0' && p[1] >= '0' && p[1] <= '9')
		p++;
	if (p != k)
		*odd = 1;
	if (!*p)
		return -1;
	for (k = p; *p; p++) {
		if (*p < '0' || *p > '9')
			return -1;
		if (p - k >= 18) {
			*odd = 1;
			return -1;
		}
		v = v * 10 + (*p - '0');
	}
	return v;
}

/* Put an entry in an index that has room for it. */
void mp_ixput(mix *x, ent *e)
{
	size_t i = vh(e->k) & (x->cap - 1);

	while (x->t[i] && x->t[i] != MP_GONE) {
		if (!strcmp(x->t[i]->k, e->k)) {
			x->t[i] = e;
			return;
		}
		i = (i + 1) & (x->cap - 1);
	}
	if (x->t[i] == MP_GONE)
		x->dead--;
	x->t[i] = e;
	x->n++;
}

/* Build or rebuild a chain's index from the chain itself. */
void mp_ixbuild(ent *h, size_t n)
{
	ent *e;

	if (!h)
		return;
	free(h->ix);
	h->ix = mp_ixnew(n);
	for (e = h; e; e = e->nx)
		mp_ixput(h->ix, e);
}

/* The entry a key names, through an index. */
ent *mp_ixfind(mix *x, const char *k)
{
	size_t i = vh(k) & (x->cap - 1), j;

	for (j = 0; j < x->cap; j++) {
		if (!x->t[i])
			return 0;
		if (x->t[i] != MP_GONE && !strcmp(x->t[i]->k, k))
			return x->t[i];
		i = (i + 1) & (x->cap - 1);
	}
	return 0;
}

/* Take an entry out of its chain's index, leaving a tombstone: the probe
   that found it has to go on finding what is past it. */
void mp_ixdel(ent *h, ent *e)
{
	size_t i, j;

	if (!h || !h->ix)
		return;
	i = vh(e->k) & (h->ix->cap - 1);
	for (j = 0; j < h->ix->cap; j++) {
		if (h->ix->t[i] == e) {
			h->ix->t[i] = MP_GONE;
			h->ix->n--;
			h->ix->dead++;
			return;
		}
		if (!h->ix->t[i])
			return;
		i = (i + 1) & (h->ix->cap - 1);
	}
}

/* The chain's last entry, written down in its head so an append is O(1). A
   chain a module linked itself has no tail yet, so it is found once. */
ent *mp_tail(ent *h)
{
	ent *t;

	if (!h)
		return 0;
	if (h->tl)
		return h->tl;
	for (t = h; t->nx; t = t->nx)
		;
	h->tl = t;
	return t;
}

/* Find an entry by key. */
ent *mp_find(ent *m, const char *k)
{
	if (m && m->ix)
		return mp_ixfind(m->ix, k);
	for (; m; m = m->nx)
		if (!strcmp(m->k, k))
			return m;
	return 0;
}

/* Find an entry by key, appending it when absent. */
ent *mp_add(ent **m, unsigned *n, const char *k)
{
	ent *e = mp_find(*m, k), *h = *m;

	if (e)
		return e;
	e = xm(sizeof *e);
	memset(e, 0, sizeof *e);
	e->k = xs(k);
	if (!h) {
		*m = e;
		e->tl = e;
	} else {
		mp_tail(h)->nx = e;
		h->tl = e;
	}
	(*n)++;
	h = *m;
	if (h->ix) {
		long nx = h->ix->next, v;
		int odd = h->ix->odd;

		if ((h->ix->n + h->ix->dead) * 4 >= h->ix->cap * 3)
			mp_ixbuild(h, *n);
		else
			mp_ixput(h->ix, e);
		/* The next index of an append, kept as v_nextk once found it. */
		v = mp_num(k, &odd);
		h->ix->odd = odd;
		h->ix->next = nx < 0 || (v < 0 && odd) ? -1 : v >= nx ? v + 1 : nx;
	} else if (*n >= HIBR_MPHASH) {
		mp_ixbuild(h, *n);
	}
	return e;
}

/* Remove the entry a key names, keeping the tail, the index and the head's
   ownership of both right. 0 when there is no such key. */
int mp_del(ent **head, unsigned *n, const char *k)
{
	ent *h = *head, *e, *prev = 0;

	if (!h)
		return 0;
	e = mp_find(h, k);
	if (!e)
		return 0;
	if (e != h)
		for (prev = h; prev->nx != e; prev = prev->nx)
			;
	mp_ixdel(h, e);
	if (h->ix && h->ix->next >= 0) {
		int odd = h->ix->odd;
		long v = mp_num(k, &odd);

		/* The highest went: the one before it in the list is the
		   highest now if it is the number below, as in any stack. */
		if (v == h->ix->next - 1)
			h->ix->next = prev && !odd && mp_num(prev->k, &odd) == v - 1 ? v : -1;
	}
	if (prev)
		prev->nx = e->nx;
	else
		*head = e->nx;
	if (e == h) {
		/* the head itself: the new one takes the tail and the index */
		ent *nh = *head;

		if (nh) {
			nh->tl = e->tl == e ? nh : e->tl;
			nh->ix = e->ix;
		} else {
			free(e->ix);
		}
		e->ix = 0;
	} else if (h->tl == e) {
		h->tl = prev;
	}
	mp_free(e->map);
	free(e->k);
	free(e->s);
	free(e);
	(*n)--;
	return 1;
}

/* Release a map and everything below it. */
void mp_free(ent *m)
{
	ent *n;

	while (m) {
		n = m->nx;
		mp_free(m->map);
		free(m->ix);
		free(m->k);
		free(m->s);
		free(m);
		m = n;
	}
}

/* Release a variable's map. */
void v_free_el(var *v)
{
	mp_free(v->map);
	v->map = 0;
	v->n = 0;
}

/* Find a variable through its namerefs, as an element or a whole array is
   reached through one in bash (Gitea #460): *nm becomes the name finally
   reached, so a caller that creates it creates the target. Bounded at 16
   hops, as hibr_get is; a reference naming an element is left alone. */
var *v_findr(sh *s, const char **nm)
{
	var *v = v_find(s, *nm);
	int hop = 0;

	while (v && (v->at & A_REF) && v->v && *v->v && !strchr(v->v, '[')) {
		if (!strcmp(v->v, *nm) || ++hop > 16) {
			lg(HIBR_LDBG, "%s: circular name reference; the reference itself is used", *nm);
			return v;
		}
		*nm = v->v;
		v = v_find(s, *nm);
	}
	return v;
}

/* Walk a subscript path below a variable already found, optionally creating the levels it crosses. */
ent *v_walk(var *v, char **ks, int nk, int make)
{
	ent *e = 0;
	ent **mp = &v->map;
	unsigned *np = &v->n;
	int i;

	for (i = 0; i < nk; i++) {
		e = make ? mp_add(mp, np, ks[i]) : mp_find(*mp, ks[i]);
		if (!e)
			return 0;
		mp = &e->map;
		np = &e->n;
	}
	return e;
}

/* Walk a subscript path, optionally creating the levels it crosses. */
ent *v_path(sh *s, const char *nm, char **ks, int nk, int make)
{
	var *v = v_findr(s, &nm);

	if (!v) {
		if (!make)
			return 0;
		hibr_set(s, nm, "", 0);
		v = v_find(s, nm);
		if (!v)
			return 0;
	}
	if (make && (v->at & A_WATCH) && v_watchask(s, nm, nk ? ks[0] : 0, 0))
		return 0;
	return v_walk(v, ks, nk, make);
}

/* Read the scalar at a subscript path. */
const char *v_getp(sh *s, const char *nm, char **ks, int nk)
{
	var *v;
	ent *e;

	if (!nk) {
		v = v_find(s, nm);
		return v ? v->v : 0;
	}
	e = v_path(s, nm, ks, nk, 0);
	return e ? e->s : 0;
}

/* Assign the scalar at a subscript path, creating levels as needed. */
void v_setp(sh *s, const char *nm, char **ks, int nk, const char *val)
{
	ent *e;
	var *v;
	char *nv;
	str ct;

	if (!nk) {
		hibr_set(s, nm, val, 0);
		return;
	}
	v = v_findr(s, &nm);
	if (v && v->ro) {
		lg(HIBR_LERR, "%s: readonly variable", nm);
		s->st = 1;
		v_refused = 1;
		return;
	}
	s_init(&ct);
	if (v && (v->at & (A_INT | A_LOW | A_UPP))) {
		const char *cv = v_coerce(s, v, val, &ct);

		lg(HIBR_LTRC, "%s's attributes reach its element too", nm);
		if (cv)
			val = cv;
	}
	if (!v) {
		hibr_set(s, nm, "", 0);
		v = v_find(s, nm);
	}
	if (v && (v->at & A_WATCH)) {
		ent *o = v_walk(v, ks, nk, 0);

		if (v_watchask(s, nm, ks[0], o && !o->map && o->s && !strcmp(o->s, val) ? 3 : 0)) {
			s_free(&ct);
			return;
		}
	}
	e = v ? v_walk(v, ks, nk, 1) : 0;
	if (!e) {
		s_free(&ct);
		return;
	}
	v->am = 1;
	nv = xs(val);
	mp_free(e->map);
	e->map = 0;
	e->n = 0;
	free(e->s);
	e->s = nv;
	if (e->ty == J_ARR || e->ty == J_OBJ)
		e->ty = 0;
	if (nk == 1 && ks[0][0] == '0' && !ks[0][1]) {
		if (!(v->at & A_REF)) {
			nv = xs(val);
			free(v->v);
			v->v = nv;
			v_named(s, nm);
		}
	}
	s_free(&ct);
	lg(HIBR_LTRC, "set %s depth %d", nm, nk);
}

/* Count the entries directly below a subscript path. */
size_t v_count(sh *s, const char *nm, char **ks, int nk)
{
	var *v = v_findr(s, &nm);
	ent *e;

	if (!v)
		return 0;
	if (!nk)
		return v->map || v->am ? v->n : 1;
	e = v_path(s, nm, ks, nk, 0);
	if (!e)
		return 0;
	return e->map || e->ty == J_ARR || e->ty == J_OBJ ? e->n : 1;
}

/* Collect the keys or the values directly below a subscript path. */
void v_list(sh *s, const char *nm, char **ks, int nk, vec *out, int keys)
{
	var *v = v_findr(s, &nm);
	ent *m, *e;

	if (!v)
		return;
	if (!nk) {
		m = v->map;
	} else {
		e = v_path(s, nm, ks, nk, 0);
		if (!e)
			return;
		m = e->map;
		if (!m) {
			if (!keys && e->s && e->ty != J_ARR && e->ty != J_OBJ)
				v_add(out, e->s);
			return;
		}
	}
	if (!m) {
		if (!keys && v->v && !v->am)
			v_add(out, v->v);
		return;
	}
	for (e = m; e; e = e->nx)
		v_add(out, keys ? e->k : (e->s ? e->s : ""));
}

/* Put values into an array from index nx on; where keys (parallel to
   vals, or null) has a key, that value sets that key and a numeric one
   moves the next index past it. A value is never read for a [key]= of its
   own: read -a, mapfile and a function's rest list hand over data. */
void v_arrput(sh *s, const char *k, vec *vals, vec *keys, long nx)
{
	size_t i;
	str ix;
	char *end, *key;
	long at;

	s_init(&ix);
	for (i = 0; i < vals->n; i++) {
		key = keys && i < keys->n ? (char *)keys->p[i] : 0;
		if (key) {
			at = strtol(key, &end, 10);
			if (*key && !*end)
				nx = at + 1;
			v_setp(s, k, &key, 1, (char *)vals->p[i]);
			continue;
		}
		ix.n = 0;
		s_num(&ix, nx++);
		key = ix.p;
		v_setp(s, k, &key, 1, (char *)vals->p[i]);
	}
	s_free(&ix);
}

/* The key after the highest numeric key in a chain of entries. Keys are compared as digit strings -- longer is larger, then byte order -- and only the largest converted, since a strtol per key per append made pushing quadratic in libc. */
long v_nextk(ent *m)
{
	ent *e;
	const char *k, *best = 0;
	size_t n, bn = 0;
	long r;

	if (m && m->ix && m->ix->next >= 0)
		return m->ix->next;

	for (e = m; e; e = e->nx) {
		k = e->k;
		while (*k == '0' && k[1] >= '0' && k[1] <= '9')
			k++;
		for (n = 0; k[n] >= '0' && k[n] <= '9'; n++)
			;
		if (!n || k[n])
			continue;
		if (!best || n > bn || (n == bn && memcmp(k, best, n) > 0)) {
			best = k;
			bn = n;
		}
	}
	r = best ? strtol(best, 0, 10) + 1 : 0;
	if (m && m->ix) {
		int odd = 0;

		for (e = m; e; e = e->nx)
			mp_num(e->k, &odd);
		m->ix->odd = odd;
		m->ix->next = bn < 18 ? r : -1;
	}
	return r;
}

/* The index an append to an array takes: one past its highest numeric key, a scalar becoming element 0 first, as a+=(x) does. */
long v_arrnext(sh *s, const char *nm)
{
	var *v = v_findr(s, &nm);

	if (!v)
		return 0;
	if (!v->map && !v->am && v->v) {
		lg(HIBR_LDBG, "%s was a scalar, and is element 0 now", nm);
		v_setel(s, nm, 0, ar_dup(s->xa, v->v, strlen(v->v)));
		return 1;
	}
	return v_nextk(v->map);
}

/* Replace a variable with an array of values. */
void v_arr(sh *s, const char *k, vec *vals)
{
	v_arrk(s, k, vals, 0);
}

/* Replace a variable with an array of values, keyed where keys says. */
void v_arrk(sh *s, const char *k, vec *vals, vec *keys)
{
	var *e;

	if (hibr_set(s, k, "", 0) != HIBR_OK)
		return;
	e = v_findr(s, &k);
	if (!e)
		return;
	if ((e->at & A_WATCH) && !e->am && v_watchask(s, k, 0, 0))
		return;
	v_free_el(e);
	e->am = 1;
	v_arrput(s, k, vals, keys, 0);
	lg(HIBR_LDBG, "map %s has %lu entries", k, (unsigned long)e->n);
}

/* Assign one element of an array, growing it as needed. */
void v_setel(sh *s, const char *k, long i, const char *val)
{
	str ix;
	char *key;

	s_init(&ix);
	s_num(&ix, i);
	key = ix.p;
	v_setp(s, k, &key, 1, val);
	s_free(&ix);
}

/* Read one element of an array. */
const char *v_getel(sh *s, const char *k, long i)
{
	str ix;
	char *key;
	const char *r;

	s_init(&ix);
	s_num(&ix, i);
	key = ix.p;
	r = v_getp(s, k, &key, 1);
	s_free(&ix);
	return r;
}

/* Report how many elements an array holds. */
size_t v_alen(sh *s, const char *k)
{
	return v_count(s, k, 0, 0);
}

/* Clone a map recursively. */
ent *m_clone(ent *m)
{
	ent *h = 0, **t = &h, *e, *last = 0;
	size_t n = 0;

	for (; m; m = m->nx) {
		e = xm(sizeof *e);
		memset(e, 0, sizeof *e);
		e->k = xs(m->k);
		e->s = m->s ? xs(m->s) : 0;
		e->map = m_clone(m->map);
		e->n = m->n;
		e->ty = m->ty;
		*t = e;
		t = &e->nx;
		last = e;
		n++;
	}
	/* The copy is its own chain: its own tail, and its own index once it is
	   long enough -- the original's belongs to the original. */
	if (h) {
		h->tl = last;
		if (n >= HIBR_MPHASH)
			mp_ixbuild(h, n);
	}
	return h;
}

/* Copy one variable, map and all, onto another name. */
void v_copy(sh *s, const char *dst, const char *src)
{
	var *a = v_find(s, src), *b;

	if (!strcmp(dst, src))
		return;
	hibr_set(s, dst, a && a->v ? a->v : "", 0);
	b = v_find(s, dst);
	if (!a || !b)
		return;
	if ((b->at & A_WATCH) && (a->map || a->am) && v_watchask(s, dst, 0, 0))
		return;
	v_free_el(b);
	b->map = m_clone(a->map);
	b->n = a->n;
	b->am = a->am;
	b->ty = a->ty;
	lg(HIBR_LTRC, "copied %s to %s", src, dst);
}

/* Copy one variable, map and all, onto the entry at a subscript path of
   another, creating the levels it crosses: what a subscripted := does with
   a result that is a map, so a function's map can be filed under a key. */
void v_copyp(sh *s, const char *dst, char **ks, int nk, const char *src)
{
	var *a = v_find(s, src);
	ent *e;

	v_setp(s, dst, ks, nk, a && a->v ? a->v : "");
	if (!a || !a->map || !nk)
		return;
	e = v_path(s, dst, ks, nk, 0);
	if (!e)
		return;
	e->map = m_clone(a->map);
	e->n = a->n;
	e->ty = a->ty;
	lg(HIBR_LTRC, "copied %s's map under %s", src, dst);
}

/* Public map access for modules. */
const char *hibr_getp(sh *s, const char *nm, char **ks, int nk)
{
	return v_getp(s, nm, ks, nk);
}

/* Public map assignment for modules. */
void hibr_setp(sh *s, const char *nm, char **ks, int nk, const char *v)
{
	v_setp(s, nm, ks, nk, v);
}

/* Public entry count for modules. */
size_t hibr_count(sh *s, const char *nm, char **ks, int nk)
{
	return v_count(s, nm, ks, nk);
}

/* Public key or value listing for modules. */
void hibr_list(sh *s, const char *nm, char **ks, int nk, vec *out, int keys)
{
	v_list(s, nm, ks, nk, out, keys);
}

/* Place a scalar in the result slot. */
void hibr_ret(sh *s, const char *v)
{
	hibr_set(s, "RET", v ? v : "", 0);
}

/* Place several values in the result slot as an array. */
void hibr_retn(sh *s, char **vals, size_t n)
{
	vec o = { 0, 0, 0 };
	size_t i;

	for (i = 0; i < n; i++)
		v_add(&o, vals[i]);
	v_arr(s, "RET", &o);
	v_free(&o);
}

/* Record an error message the way fail does. */
void hibr_fail(sh *s, const char *msg)
{
	hibr_set(s, "ERRMSG", msg ? msg : "", 0);
}

/* Remove the entry at a subscript path. */
int v_delp(sh *s, const char *nm, char **ks, int nk)
{
	var *v = v_findr(s, &nm);
	ent **mp, *e;
	unsigned *np;
	int i;

	if (!v || nk < 1)
		return HIBR_FAIL;
	mp = &v->map;
	np = &v->n;
	for (i = 0; i < nk - 1; i++) {
		e = mp_find(*mp, ks[i]);
		if (!e)
			return HIBR_FAIL;
		mp = &e->map;
		np = &e->n;
	}
	if ((v->at & A_WATCH) && mp_find(*mp, ks[nk - 1]) && v_watchask(s, nm, ks[0], 0))
		return HIBR_FAIL;
	if (!mp_del(mp, np, ks[nk - 1]))
		return HIBR_FAIL;
	if (nk == 1 && !strcmp(ks[0], "0") && !(v->at & A_REF)) {
		lg(HIBR_LTRC, "%s lost element 0, which $%s reads", nm, nm);
		free(v->v);
		v->v = xs("");
	}
	return HIBR_OK;
}
