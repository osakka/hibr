#include "pri.h"
#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <termios.h>
#include <time.h>
#include <sys/select.h>
#include <unistd.h>

extern const hibr_bi bitab[];

/* Return the working directory in freshly allocated memory. */
char *cwd(void)
{
	size_t n = 64;
	char *p = xm(n);

	while (!getcwd(p, n)) {
		if (errno != ERANGE) {
			free(p);
			return 0;
		}
		n *= 2;
		p = xr(p, n);
	}
	return p;
}

/* Change the working directory. */
int b_cd(sh *s, int ac, char **av)
{
	const char *t;
	char *old, *now;
	int i = 1;

	for (; i < ac && av[i][0] == '-' && av[i][1]; i++) {
		if (!strcmp(av[i], "--")) {
			i++;
			break;
		}
		if (strspn(av[i] + 1, "LPe@") != strlen(av[i] + 1)) {
			lg(HIBR_LERR, "cd: %s: invalid option", av[i]);
			return 2;
		}
	}
	if (i < ac && !*av[i]) {
		lg(HIBR_LDBG, "cd to an empty name stays where it is, as bash's does");
		return HIBR_OK;
	}
	t = i < ac ? av[i] : hibr_get(s, "HOME");
	old = cwd();
	if (!t)
		t = "/";
	if (i < ac && !strcmp(av[i], "-")) {
		t = hibr_get(s, "OLDPWD");
		if (!t) {
			lg(HIBR_LERR, "cd: OLDPWD not set");
			free(old);
			return HIBR_FAIL;
		}
		if (chdir(t) < 0) {
			lg(HIBR_LERR, "cd: %s: %s", t, strerror(errno));
			free(old);
			return HIBR_FAIL;
		}
		puts(t);
	}
	if (!(i < ac && !strcmp(av[i], "-"))) {
		const char *cp = hibr_get(s, "CDPATH");
		int done = 0;
		if (cp && *cp && t[0] != '/' && t[0] != '.') {
			while (*cp && !done) {
				const char *e = strchr(cp, ':');
				size_t n = e ? (size_t)(e - cp) : strlen(cp);
				str d;
				s_init(&d);
				s_add(&d, n ? cp : ".", n ? n : 1);
				s_ch(&d, '/');
				s_cat(&d, t);
				if (chdir(d.p) == 0) {
					done = 1;
					if (n && !(n == 1 && cp[0] == '.'))
						puts(d.p);
				}
				s_free(&d);
				if (!e)
					break;
				cp = e + 1;
			}
		}
		if (!done && chdir(t) < 0) {
			lg(HIBR_LERR, "cd: %s: %s", t, strerror(errno));
			free(old);
			return HIBR_FAIL;
		}
	}
	now = cwd();
	if (old)
		hibr_set(s, "OLDPWD", old, 1);
	if (now)
		hibr_set(s, "PWD", now, 1);
	lg(HIBR_LDBG, "cwd is now %s", now ? now : "?");
	free(old);
	free(now);
	return HIBR_OK;
}

/* Print the working directory. */
int b_pwd(sh *s, int ac, char **av)
{
	char *p = cwd();

	(void)s;
	(void)ac;
	(void)av;
	if (!p) {
		lg(HIBR_LERR, "pwd: %s", strerror(errno));
		return HIBR_FAIL;
	}
	puts(p);
	free(p);
	return HIBR_OK;
}

/* Write arguments to standard output. */
int b_echo(sh *s, int ac, char **av)
{
	int i = 1, nl = 1, esc = 0;
	str o;

	(void)s;
	for (; i < ac && av[i][0] == '-' && av[i][1]; i++) {
		const char *f = av[i] + 1;
		for (; *f && strchr("neE", *f); f++)
			;
		if (*f)
			break;
		for (f = av[i] + 1; *f; f++) {
			if (*f == 'n')
				nl = 0;
			else if (*f == 'e')
				esc = 1;
			else
				esc = 0;
		}
	}
	if ((i < ac || nl) && rd_gone("echo"))
		return HIBR_FAIL;
	for (; i < ac; i++) {
		if (esc) {
			s_init(&o);
			if (pf_esc(&o, av[i], PF_STOP)) {
				fwrite(o.p ? o.p : "", 1, o.n, stdout);
				s_free(&o);
				return HIBR_OK;
			}
			fwrite(o.p ? o.p : "", 1, o.n, stdout);
			s_free(&o);
		} else {
			fputs(av[i], stdout);
		}
		if (i + 1 < ac)
			fputc(' ', stdout);
	}
	if (nl)
		fputc('\n', stdout);
	return HIBR_OK;
}

/* Take a variable out of the environment children get, keeping its value. */
void b_unexp(sh *s, const char *nm)
{
	var *v = v_find(s, nm);

	if (v)
		v->ex = 0;
	unsetenv(nm);
	lg(HIBR_LDBG, "%s is no longer exported", nm);
}

/* Mark variables for export or list the exported set. */
int b_exp(sh *s, int ac, char **av)
{
	int i, un = 0;
	char *q, *e;
	var *v;

	for (i = 1; i < ac && av[i][0] == '-' && av[i][1]; i++) {
		if (!strcmp(av[i], "--")) {
			i++;
			break;
		}
		if (!strcmp(av[i], "-n"))
			un = 1;
		else if (strcmp(av[i], "-p")) {
			lg(HIBR_LERR, "export: %s: invalid option", av[i]);
			return 2;
		}
	}
	if (i >= ac) {
		str o;
		s_init(&o);
		b_vlist(s, &o, 1, 0);
		b_out(s, &o);
		s_free(&o);
		return HIBR_OK;
	}
	for (; i < ac; i++) {
		q = strchr(av[i], '[');
		if (q && (!(e = strchr(av[i], '=')) || q < e)) {
			char sv = *q;
			*q = 0;
			lg(HIBR_LERR, "export: %s[...]: not a valid identifier",
			   av[i]);
			*q = sv;
			return HIBR_FAIL;
		}
		q = strchr(av[i], '=');
		if (q) {
			*q = 0;
			v_assign(s, av[i], q + 1, !un, 1);
			if (un)
				b_unexp(s, av[i]);
			else
				asg_fix(av[i]);
			*q = '=';
			continue;
		}
		if (un) {
			b_unexp(s, av[i]);
			continue;
		}
		v = v_find(s, av[i]);
		if (v) {
			v->ex = 1;
			setenv(av[i], v->v ? v->v : "", 1);
		} else {
			hibr_set(s, av[i], "", 1);
		}
		asg_fix(av[i]);
	}
	return HIBR_OK;
}

/* Put a split word back: the [ at br and every ] cut before ke. */
void bi_unkeys(char *br, char *ke)
{
	*br = '[';
	for (br++; (br += strlen(br)) < ke; br++)
		*br = ']';
}

/* Read the subscripts from just past br into ks: the one scan of a
   subscript chain. Each ends where xsubend says; how says how a target
   given as text is read again when that does not take it whole -- 1, at
   the next ]; 2, one subscript to the last ]. Each key is resolved as a
   subscript of word, a negative index counted back from its last, and
   read in place: its ] is cut to a NUL, never copied, so it lives as long
   as the word, and bi_unkeys puts the ] back. The answer is the byte after
   the last ], which is not a [; 0, with word and ks as they were, when one
   does not close. With no ks the extent alone is found and nothing is
   cut. The caller has cut the name at br. */
char *bi_chain(sh *s, char *word, char *br, const char *mk, vec *ks, int how)
{
	char *r = br + 1, *end, *k;
	size_t n0 = ks ? ks->n : 0;

	for (;;) {
		end = !how ? xsubend(r, mk ? mk + (r - word) : 0) :
		      how == 1 ? strchr(r, ']') : strrchr(r, ']');
		if (!end)
			break;
		if (ks) {
			*end = 0;
			k = xkey_q(s, word, r, mk ? mk + (r - word) : 0);
			v_add(ks, k);
			if (k[0] == '-' && isdigit((unsigned char)k[1]) &&
			    !xassoc(s, word))
				ks->p[ks->n - 1] = xneg(s, word, (char **)ks->p,
							(int)ks->n - 1);
		}
		r = end + 1;
		if (*r != '[')
			return r;
		r++;
	}
	if (ks) {
		bi_unkeys(br, r);
		*br = 0;
		ks->n = n0;
	}
	return 0;
}

/* Split name[sub]... into its name and key path, honouring a quoted
   subscript: where each subscript ends is xsubend's, so a ] or = a key
   holds is the key's. The name is left cut at the [ and each key at its
   ], read in place; *ke is where the chain ends, for bi_unkeys. A target
   given as text can be read that way and not take the whole word --
   unset S[$x] with x='p[q' -- and then it is read again as each
   subscript ending at the next ], and failing that as one key from the
   first [ to the last ]: the old reading kept, and bash's unset's. With
   no ] at the end it is no subscript: 0, the word as it was, which a
   caller reports as not a valid identifier. */
char *bi_keys(sh *s, char *word, const char *mk, vec *ks, char **ke)
{
	char *br = strchr(word, '['), *r;
	size_t n0 = ks->n;
	int how;

	if (!br)
		return 0;
	*br = 0;
	for (how = 0; how < 3; how++) {
		r = bi_chain(s, word, br, mk, ks, how);
		if (r && !*r) {
			if (how)
				lg(HIBR_LDBG, "%s: subscripts read as text (%d)", word, how);
			*ke = r;
			return br;
		}
		if (r) {
			bi_unkeys(br, r);
			*br = 0;
			ks->n = n0;
		}
	}
	lg(HIBR_LDBG, "%s[%s: no subscript ends there", word, br + 1);
	*br = '[';
	return 0;
}

/* Assign a value to a name or to name[sub]..., the target split as
   bi_keys splits it: read and printf -v reach a variable this one way. */
int bi_setk(sh *s, char *nm, const char *mk, const char *val)
{
	vec *ks;
	char *br, *ke;
	int rc = HIBR_OK;

	if (!strchr(nm, '['))
		return v_assign(s, nm, val, 0, 1);
	ks = vb_get(s);
	br = bi_keys(s, nm, mk, ks, &ke);
	if (br) {
		v_refused = 0;
		v_setp(s, nm, (char **)ks->p, (int)ks->n, val);
		if (v_refused)
			rc = HIBR_FAIL;
		bi_unkeys(br, ke);
	} else {
		lg(HIBR_LERR, "`%s': not a valid identifier", nm);
		rc = HIBR_FAIL;
	}
	vb_put(s, ks);
	return rc;
}

/* Read name[sub]..., the target split as bi_keys splits it: what a name
   reference to an element reads. The answer lives in the variable table. */
const char *bi_getk(sh *s, const char *nm)
{
	vec *ks = vb_get(s);
	char *c = xs(nm), *br, *ke;
	const char *v = 0;

	br = bi_keys(s, c, 0, ks, &ke);
	if (br) {
		v = v_getp(s, c, (char **)ks->p, (int)ks->n);
		bi_unkeys(br, ke);
	}
	vb_put(s, ks);
	free(c);
	return v;
}

/* What a command name changes about how its own arguments expand:
   1 = it reads their quote mask, 2 = its name=value words are assignments,
   4 = a name=(...) array is assigned before it runs rather than after, which
   readonly and export need and the declaring builtins must not have,
   8 = it reads them only when its first argument is a literal -v and the
   next a subscripted target (printf -v h["a-b"] is the key a-b), so no
   other printf builds a mask.
   One switch, called once per command, because every command pays for it. */
int bi_argk(const char *nm)
{
	switch (*nm) {
	case 'a':
		return !strcmp(nm, "arr") ? 1 : 0;
	case 'u':
		return !strcmp(nm, "unset") ? 1 : 0;
	case 'c':
		return !strcmp(nm, "command") ? 1 : 0;
	case 'r':
		if (!strcmp(nm, "read"))
			return 1;
		return !strcmp(nm, "readonly") ? 6 : 0;
	case 'l':
		return !strcmp(nm, "local") ? 2 : 0;
	case 'd':
		return !strcmp(nm, "declare") ? 2 : 0;
	case 't':
		return !strcmp(nm, "typeset") ? 2 : 0;
	case 'e':
		return !strcmp(nm, "export") ? 6 : 0;
	case 'j':
		return !strcmp(nm, "json") ? 1 : 0;
	case 'p':
		return !strcmp(nm, "printf") ? 8 : 0;
	}
	return 0;
}

/* Remove the function named nm, if there is one. */
void bi_unfn(sh *s, const char *nm)
{
	size_t j;

	if (!fn_find(s, nm))
		return;
	j = s->fni;
	s->fns.p[j] = s->fns.p[s->fns.n - 1];
	s->fsrc.p[j] = s->fsrc.p[s->fns.n - 1];
	s->fns.n--;
	s->fsrc.n--;
	s->fhok = 0;
}

/* Remove variables or functions: -v only a variable, -f only a function,
   -n a nameref itself; with neither, the variable, or the function when no
   variable has the name. A plain name reaches through a nameref, as in bash. */
int b_unset(sh *s, int ac, char **av)
{
	int i = 1, vo = 0, fo = 0, no = 0, rc = HIBR_OK, hop;
	const char *f, *nm;
	var *v;

	for (; i < ac && av[i][0] == '-' && av[i][1]; i++) {
		if (!strcmp(av[i], "--")) {
			i++;
			break;
		}
		for (f = av[i] + 1; *f; f++) {
			if (*f == 'v') {
				vo = 1;
			} else if (*f == 'f') {
				fo = 1;
			} else if (*f == 'n') {
				no = 1;
			} else {
				lg(HIBR_LERR, "unset: -%c: invalid option", *f);
				lg(HIBR_LERR, "unset: usage: unset [-f] [-v] [-n] [name ...]");
				return 2;
			}
		}
	}
	if (vo && fo) {
		lg(HIBR_LERR, "unset: cannot simultaneously unset a function and a variable");
		return HIBR_FAIL;
	}
	for (; i < ac; i++) {
		if (fo) {
			if (fn_isro(av[i])) {
				lg(HIBR_LERR, "unset: %s: cannot unset: readonly function", av[i]);
				rc = HIBR_FAIL;
				continue;
			}
			bi_unfn(s, av[i]);
			continue;
		}
		{
			vec *ks = vb_get(s);
			char *ke, *br = bi_keys(s, av[i],
					   s->amask ? s->amask[i] : 0, ks, &ke);
			if (br) {
				if (vo && !isname(av[i])) {
					bi_unkeys(br, ke);
					lg(HIBR_LERR, "unset: `%s': not a valid identifier", av[i]);
					rc = HIBR_FAIL;
				} else {
					v_refused = 0;
					v_delp(s, av[i], (char **)ks->p, (int)ks->n);
					if (v_refused)
						rc = HIBR_FAIL;
					bi_unkeys(br, ke);
				}
				vb_put(s, ks);
				continue;
			}
			vb_put(s, ks);
		}
		if (vo && !isname(av[i])) {
			lg(HIBR_LERR, "unset: `%s': not a valid identifier", av[i]);
			rc = HIBR_FAIL;
			continue;
		}
		v = v_find(s, av[i]);
		nm = av[i];
		if (no) {
			if (!v || !(v->at & A_REF))
				continue;
		} else {
			for (hop = 0; v && (v->at & A_REF) && v->v && *v->v &&
			     hop < 16; hop++) {
				nm = v->v;
				v = v_find(s, nm);
			}
		}
		if (!v) {
			if (!vo && !no && fn_isro(av[i])) {
				lg(HIBR_LERR, "unset: %s: cannot unset: readonly function", av[i]);
				rc = HIBR_FAIL;
			} else if (!vo && !no) {
				bi_unfn(s, av[i]);
			}
			continue;
		}
		if (v->ro) {
			lg(HIBR_LERR, "unset: %s: cannot unset: readonly variable", nm);
			rc = HIBR_FAIL;
			continue;
		}
		lg(HIBR_LTRC, "unset: %s%s", nm, nm == av[i] ? "" : " through a nameref");
		v_refused = 0;
		v_del(s, nm);
		if (v_refused)
			rc = HIBR_FAIL;
	}
	return rc;
}

/* Read a builtin's numeric argument as bash does -- blanks around it, a
   sign, decimal digits, nothing too large -- and say so when it is not
   one (Gitea #454). */
int bi_num(const char *who, const char *w, long *v)
{
	if (t_int(w, v))
		return 1;
	lg(HIBR_LERR, "%s: %s: numeric argument required", who, w);
	return 0;
}

/* A second operand where one is taken: said, and the rest of the line given
   up with status 1, as bash's does, so the next line still runs. */
int bi_many(sh *s, const char *who)
{
	lg(HIBR_LERR, "%s: too many arguments", who);
	s->stop = 1;
	ex_abline = 1;
	return s->st = 1;
}

/* Leave the shell, with the status modulo 256 as the system keeps it. */
int b_exit(sh *s, int ac, char **av)
{
	long v;

	if (ac > 1 && !bi_num("exit", av[1], &v)) {
		s->quit = 1;
		return s->st = 2;
	}
	if (ac > 2)
		return bi_many(s, "exit");
	s->quit = 1;
	if (ac > 1)
		s->st = (int)(v & 255);
	return s->st;
}

/* Place a function's result in the result slot and return.

   `ret -k`: the result is what the slot holds now -- what the last command
   left, a map and its types included -- passed on as this function's own. */
int b_ret(sh *s, int ac, char **av)
{
	const char *v = ac > 1 ? av[1] : "";
	vec *o;
	int i;

	if (!s->dep && !ex_srcs) {
		lg(HIBR_LERR, "ret: can only `ret' from a function or sourced script");
		return s->st = 2;
	}
	if (ac == 2 && !strcmp(av[1], "-k")) {
		const char *k = hibr_get(s, "RET");

		if (s->rty && *s->rty && !ty_ok(s->rty, k ? k : "")) {
			lg(HIBR_LERR, "ret: declared %s, got '%s'", s->rty,
			   k ? k : "");
			s->ret = 1;
			return s->st = 2;
		}
		s->ret = 1;
		ex_retd = 1;
		return s->st = HIBR_OK;
	}
	if (s->rty && *s->rty && !ty_ok(s->rty, v)) {
		lg(HIBR_LERR, "ret: declared %s, got '%s'", s->rty, v);
		s->ret = 1;
		return s->st = 2;
	}
	if (ac > 2) {
		o = vb_get(s);
		for (i = 1; i < ac; i++)
			v_add(o, av[i]);
		v_arr(s, "RET", o);
		vb_put(s, o);
	} else {
		hibr_set(s, "RET", v, 0);
	}
	lg(HIBR_LTRC, "ret slot holds %d value(s)", ac - 1);
	s->ret = 1;
	ex_retd = 1;
	return s->st = HIBR_OK;
}

/* Return from a function or sourced file. */
int b_retf(sh *s, int ac, char **av)
{
	if (!s->dep && !ex_srcs) {
		lg(HIBR_LERR, "return: can only `return' from a function or sourced script");
		return s->st = 2;
	}
	long v;

	if (ac > 1 && !bi_num("return", av[1], &v)) {
		s->ret = 1;
		return s->st = 2;
	}
	if (ac > 2)
		return bi_many(s, "return");
	s->ret = 1;
	if (ac > 1)
		s->st = (int)(v & 255);
	return s->st;
}

/* How many loops break or continue leaves: 0 when the count is out of
   range, which leaves every loop with status 1; a count that is no number
   ends a script with 128 -- both as bash's do. */
int bi_loops(sh *s, const char *who, int ac, char **av)
{
	long v = 1;

	if (ac > 1 && !bi_num(who, av[1], &v)) {
		s->st = 128;
		if (!s->it)
			s->quit = 1;
		return -1;
	}
	if (ac > 2) {
		bi_many(s, who);
		return -1;
	}
	if (v < 1) {
		lg(HIBR_LERR, "%s: %ld: loop count out of range", who, v);
		return 0;
	}
	if (v > ex_loops) {
		lg(HIBR_LDBG, "%s %ld leaves the %d loops there are", who, v,
		   ex_loops);
		v = ex_loops;
	}
	return (int)v;
}

/* Leave one or more enclosing loops. */
int b_brk(sh *s, int ac, char **av)
{
	int n;

	if (!ex_loops) {
		lg(HIBR_LERR, "break: only meaningful in a `for', `while', or `until' loop");
		return HIBR_OK;
	}
	n = bi_loops(s, "break", ac, av);
	if (n < 0)
		return s->st;
	if (!n) {
		s->brk = ex_loops;
		return HIBR_FAIL;
	}
	s->brk = n;
	return HIBR_OK;
}

/* Continue one or more enclosing loops. */
int b_cont(sh *s, int ac, char **av)
{
	int n;

	if (!ex_loops) {
		lg(HIBR_LERR, "continue: only meaningful in a `for', `while', or `until' loop");
		return HIBR_OK;
	}
	n = bi_loops(s, "continue", ac, av);
	if (n < 0)
		return s->st;
	if (!n) {
		s->brk = ex_loops;
		return HIBR_FAIL;
	}
	s->cont = n;
	return HIBR_OK;
}

/* Drop leading positional parameters: a count larger than there are
   fails quietly, as bash's does. */
int b_shift(sh *s, int ac, char **av)
{
	long n = 1;

	if (ac > 1 && !bi_num("shift", av[1], &n))
		return HIBR_FAIL;
	if (ac > 2)
		return bi_many(s, "shift");
	if (n < 0) {
		lg(HIBR_LERR, "shift: %ld: shift count out of range", n);
		return HIBR_FAIL;
	}
	if (n > s->ac)
		return HIBR_FAIL;
	v_pos(s, s->ac - (int)n, s->av + n);
	return HIBR_OK;
}

/* Set shell options and positional parameters. */
int b_set(sh *s, int ac, char **av)
{
	int i = 1, on;
	const char *p;

	if (ac == 1) {
		str o;
		s_init(&o);
		b_vlist(s, &o, 0, 1);
		b_declf(s, 1, 0, 0, 0, &o);
		b_out(s, &o);
		s_free(&o);
		return HIBR_OK;
	}
	for (; i < ac; i++) {
		if (!strcmp(av[i], "--")) {
			i++;
			break;
		}
		if (av[i][0] != '-' && av[i][0] != '+')
			break;
		if (!av[i][1] && av[i][0] == '-') {
			lg(HIBR_LDBG, "set - ends the options and turns xtrace off, as bash's does");
			sh_optset(s, "xtrace", 0);
			i++;
			if (i >= ac)
				return HIBR_OK;
			break;
		}
		if (!av[i][1]) {
			lg(HIBR_LERR, "set: %s: unknown option", av[i]);
			return HIBR_FAIL;
		}
		if (!strcmp(av[i], "-d") && i + 1 < ac) {
			if (v_setlevel(s, av[++i]) != HIBR_OK)
				return HIBR_FAIL;
			lg(HIBR_LINF, "log level %s", lg_name(hibr_lv));
			continue;
		}
		if (av[i][1] == 'o' && !av[i][2]) {
			on = av[i][0] == '-';
			if (i + 1 >= ac) {
				sh_optlist(s, on ? 0 : 1);
				continue;
			}
			if (sh_optset(s, av[++i], on) != HIBR_OK)
				return HIBR_FAIL;
			continue;
		}
		on = av[i][0] == '-';
		{
			int at = i;

			for (p = av[at] + 1; *p; p++) {
				if (*p == 'o') {
					if (i + 1 >= ac) {
						sh_optlist(s, on ? 0 : 1);
						continue;
					}
					if (sh_optset(s, av[++i], on) != HIBR_OK)
						return HIBR_FAIL;
					continue;
				}
				if (!sh_optltr(*p)) {
					lg(HIBR_LERR, "set: %c%c: unknown option",
					   av[at][0], *p);
					return HIBR_FAIL;
				}
				if (sh_optch(s, *p, on) != HIBR_OK)
					return HIBR_FAIL;
			}
		}
	}
	if (i < ac || (ac > 1 && !strcmp(av[ac - 1], "--")))
		v_pos(s, ac - i, av + i);
	return HIBR_OK;
}

/* The value of a short option, attached to it or the next argument. */
char *bi_oval(int ac, char **av, int *i, size_t len)
{
	if (av[*i][1 + len])
		return av[*i] + 1 + len;
	if (*i + 1 < ac)
		return av[++*i];
	return 0;
}

/* How many characters n bytes hold: a byte that does not continue a UTF-8
   sequence starts one. read's -n and -N count these (ADR 0021). */
int bi_u8chars(const char *p, size_t n)
{
	size_t i;
	int c = 0;

	for (i = 0; i < n; i++)
		if (((unsigned char)p[i] & 0xc0) != 0x80)
			c++;
	return c;
}

/* How many continuation bytes a UTF-8 lead byte promises. */
int bi_u8more(unsigned char c)
{
	if ((c & 0xe0) == 0xc0)
		return 1;
	if ((c & 0xf0) == 0xe0)
		return 2;
	if ((c & 0xf8) == 0xf0)
		return 3;
	return 0;
}

/* Count one more byte of what read takes: 1 once the want-th character is
   whole. A continuation byte nobody promised counts as a character of its
   own, so a stray one cannot stall the count. */
int bi_u8step(unsigned char c, int want, int *chars, int *need)
{
	if (*need && (c & 0xc0) == 0x80)
		(*need)--;
	else {
		(*chars)++;
		*need = bi_u8more(c);
	}
	return want && *chars >= want && !*need;
}

/* read's block buffer, taken once: a read of a seekable file allocated and freed 4 kB per call (Gitea #451). */
static char *bi_rdbuf;

/* Add what read took to b, less any NUL byte, which bash drops too --
   unless NUL is the delimiter, when there is none left to drop. */
void bi_rdadd(str *b, const char *p, size_t n, int delim)
{
	const char *z;

	if (!delim) {
		s_add(b, p, n);
		return;
	}
	while (n && (z = memchr(p, 0, n))) {
		s_add(b, p, (size_t)(z - p));
		n -= (size_t)(z - p) + 1;
		p = z + 1;
	}
	s_add(b, p, n);
}

/* One delimited run from a descriptor, for `read` and `mapfile`.

   A descriptor that can be seeked is read a block at a time and put back --
   lseek to just past the delimiter -- which is how `in_line` has always read
   a script. A pipe, a socket or a terminal cannot be put back, so there it
   stays one byte a syscall, which is the reason this ever was one: `read`
   must not consume a byte the next command would want.

   It matters more than it looks. `while read -r l; do :; done < file` over a
   950 kB file made 948,892 read calls, one a byte, 0.30 s of it in the
   kernel -- and the desktop's own mount scan read /proc/mounts the same way
   on a machine where that file is 6 kB, several times a second. Blocks make
   it 2 calls a line.

   want caps how much is taken. exact says whether the delimiter still ends
   the read before that cap is reached: it does for `read -n`, which takes N
   characters *or* the delimiter, whichever comes first, and it does not for
   `read -N`, which is the form that takes exactly N and keeps a delimiter
   among them (Gitea #107). Both spellings read N bytes regardless until
   0.99.144, which made them one command written two ways.
   Returns the last read's own result, so the caller can still tell end of
   file from a delimiter. dl, when not 0, is a CLOCK_MONOTONIC deadline in
   milliseconds for the whole read, as `read -t` means it in bash: a pipe
   that sends half a line and then nothing more -- an interactive
   program's prompt -- used to hold the read until a newline came, however
   short the timeout, which froze a desktop draining such a program (Gitea
   #327's sibling, 0.99.272). On the deadline *tout is set and what was
   taken is kept. A file never blocks, so only the byte path waits.
   A datagram socket -- `/dev/udp` -- is read a datagram at a time instead
   of a byte at a time: each read takes a whole datagram and drops what it
   did not ask for, so a byte read kept a reply's first byte and threw the
   rest away, and `read -N 12` then waited for a datagram that never came.
   What follows the delimiter or the count in one datagram is lost, as it
   is in bash, which reads such a socket in blocks too. */
/* The shell a read is for, so a wait can ask whether a trapped signal should end it. */
sh *bi_rdsh;

/* A read interrupted by a trapped signal runs the trap there, as bash does, and reads on unless the trap ended the shell: then 1, with *tout 2. */
int bi_rdintr(int *tout)
{
	sh *s = bi_rdsh;

	if (!s || !tr_waitsig(s))
		return 0;
	lg(HIBR_LDBG, "read: a trapped signal; its trap runs inside the wait");
	tr_run(s);
	bi_rdsh = s;
	if (!s->quit && !s->stop)
		return 0;
	if (tout)
		*tout = 2;
	return 1;
}

long bi_rddelim(int fd, int delim, int want, int exact, str *b, long long dl,
		int *tout)
{
	long n = 0, i, cut;
	char c, *buf;
	struct pollfd q;
	long long left;
	int chars = want ? bi_u8chars(b->p, b->n) : 0, need = 0, end;

	if (want && chars >= want)
		return 1;
	if (lseek(fd, 0, SEEK_CUR) == (off_t)-1) {
		if (net_isdgram(fd))
			return bi_rddgram(fd, delim, want, exact, b, dl, tout);
		for (;;) {
			if (dl) {
				left = dl - bi_ms();
				q.fd = fd;
				q.events = POLLIN;
				if (left <= 0 || poll(&q, 1, (int)left) == 0) {
					if (tout)
						*tout = 1;
					return -1;
				}
			}
			n = read(fd, &c, 1);
			if (n < 0 && errno == EINTR) {
				if (bi_rdintr(tout))
					return -1;
				continue;
			}
			if (n != 1)
				break;
			if (!exact && (unsigned char)c == (unsigned char)delim &&
			    !need)
				break;
			if (c || !delim) {
				s_ch(b, c);
				if (want && bi_u8step((unsigned char)c, want,
						      &chars, &need))
					break;
			}
		}
		if (!n && want && chars >= want) {
			lg(HIBR_LDBG, "read: input ended inside the last character; it counts");
			n = 1;
		}
		return n;
	}
	if (!bi_rdbuf)
		bi_rdbuf = xm(HIBR_IOCH);
	buf = bi_rdbuf;
	for (;;) {
		if (dl && bi_ms() >= dl) {
			if (tout)
				*tout = 1;
			n = -1;
			break;
		}
		n = read(fd, buf, HIBR_IOCH);
		if (!n && want && chars >= want) {
			lg(HIBR_LDBG, "read: input ended inside the last character; it counts");
			n = 1;
			break;
		}
		if (n <= 0)
			break;
		cut = -1;
		end = 0;
		for (i = 0; i < n; i++) {
			if (!exact && !need &&
			    (unsigned char)buf[i] == (unsigned char)delim) {
				end = 1;
				break;
			}
			if (want && (buf[i] || !delim) &&
			    bi_u8step((unsigned char)buf[i], want, &chars,
				      &need)) {
				cut = i + 1;
				break;
			}
		}
		if (end) {
			bi_rdadd(b, buf, (size_t)i, delim);
			lseek(fd, (off_t)(i + 1 - n), SEEK_CUR);
			n = 1;
			break;
		}
		if (cut >= 0) {
			bi_rdadd(b, buf, (size_t)cut, delim);
			if (cut < n)
				lseek(fd, (off_t)(cut - n), SEEK_CUR);
			break;
		}
		bi_rdadd(b, buf, (size_t)n, delim);
	}
	return n;
}

/* bi_rddelim for a datagram socket: each datagram whole, then its bytes. */
long bi_rddgram(int fd, int delim, int want, int exact, str *b, long long dl,
		int *tout)
{
	long n = 0, i;
	char *buf;
	size_t cap;
	struct pollfd q;
	long long left;
	int chars = want ? bi_u8chars(b->p, b->n) : 0, need = 0, full = 0;

	lg(HIBR_LDBG, "read: fd %d is a datagram socket, read a datagram at a time", fd);
	for (;;) {
		if (dl) {
			left = dl - bi_ms();
			q.fd = fd;
			q.events = POLLIN;
			if (left <= 0 || poll(&q, 1, (int)left) == 0) {
				if (tout)
					*tout = 1;
				return -1;
			}
		}
		cap = HIBR_DGRAM;
		buf = xm(cap);
		n = read(fd, buf, cap);
		if (n < 0 && errno == EINTR) {
			free(buf);
			if (bi_rdintr(tout))
				return -1;
			continue;
		}
		if (n <= 0) {
			free(buf);
			return n;
		}
		for (i = 0; i < n; i++) {
			if (!exact && !need &&
			    (unsigned char)buf[i] == (unsigned char)delim)
				break;
			if (buf[i] || !delim) {
				s_ch(b, buf[i]);
				if (want && bi_u8step((unsigned char)buf[i],
						      want, &chars, &need)) {
					full = 1;
					break;
				}
			}
		}
		free(buf);
		if (i < n || full)
			return 1;
	}
}

/* Milliseconds on a clock nobody sets, for read's deadline. */
long long bi_ms(void)
{
	struct timespec t;

	clock_gettime(CLOCK_MONOTONIC, &t);
	return (long long)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

/* Pad read's quote mask with unquoted bytes up to k, the length of b. */
void bi_rdpad(str *m, size_t k)
{
	if (m->n >= k)
		return;
	s_grow(m, k - m->n);
	memset(m->p + m->n, 0, k - m->n);
	m->n = k;
	m->p[k] = 0;
}

/* Take read's backslashes out of b from byte at, marking each quoted byte in m; 1 when a lone backslash ended it. */
int bi_rdesc(str *b, str *m, size_t at)
{
	char *q = b->n > at ? memchr(b->p + at, '\\', b->n - at) : 0;
	size_t i, w;
	int end = 0;

	if (!q) {
		if (m->n)
			bi_rdpad(m, b->n);
		return 0;
	}
	w = (size_t)(q - b->p);
	bi_rdpad(m, w);
	s_grow(m, b->n - m->n);
	for (i = w; i < b->n; i++) {
		if (b->p[i] == '\\') {
			if (++i == b->n) {
				end = 1;
				break;
			}
			if (b->p[i] == '\n')
				continue;
			m->p[w] = 1;
		} else {
			m->p[w] = 0;
		}
		b->p[w++] = b->p[i];
	}
	b->n = m->n = w;
	b->p[w] = m->p[w] = 0;
	return end;
}

/* Append c to b as a byte a backslash quoted. */
void bi_rdq(str *b, str *m, int c)
{
	bi_rdpad(m, b->n);
	s_ch(m, 1);
	s_ch(b, c);
}

/* bi_rddelim without -r: a backslash quotes the next byte, kept in m, a
   backslash-newline joins the next line on, and counts are of what is left;
   a backslash is never the delimiter, so -d '\' reads to the end. */
long bi_rdbs(int fd, int delim, int want, int exact, str *b, str *m,
	     long long dl, int *tout)
{
	long n;
	size_t at;
	int hit;

	if (delim == '\\')
		exact = 1;
	for (;;) {
		at = b->n;
		n = bi_rddelim(fd, delim, want, exact, b, dl, tout);
		if (n <= 0) {
			bi_rdesc(b, m, at);
			return n;
		}
		hit = !exact && !(want && bi_u8chars(b->p, b->n) >= want);
		if (bi_rdesc(b, m, at)) {
			if (hit) {
				lg(HIBR_LDBG, "read: an escaped delimiter, reading on");
				if (delim != '\n' && delim)
					bi_rdq(b, m, delim);
				continue;
			}
			at = b->n;
			n = bi_rddelim(fd, delim, bi_u8chars(b->p, at) + 1, 1,
				       b, dl, tout);
			if (n <= 0)
				return n;
			if (b->p[at] == '\n') {
				b->n = at;
				b->p[at] = 0;
			} else {
				bi_rdpad(m, at);
				s_ch(m, 1);
			}
		} else if (hit) {
			return n;
		}
		if (!want || bi_u8chars(b->p, b->n) >= want)
			return n;
	}
}

/* What read's last variable takes: the rest of the line, less trailing IFS
   whitespace -- and, when that rest is one field and a single delimiter after
   it, less the delimiter too, which is bash's rule: a:b: gives b, a:b:: b::.
   A rest of several fields loses trailing IFS whitespace even where a
   backslash quoted it, which is bash's strip_trailing_ifs_whitespace. */
void bi_rdrest(str *b, const char *m, size_t *p, const char *ifs, size_t *fs,
	       size_t *fe)
{
	size_t i = *p, k, j;

	if (!i)
		while (i < b->n && xifsws(b->p, m, i, ifs))
			i++;
	*fs = i;
	*fe = b->n;
	*p = b->n;
	while (*fe > *fs && xifsws(b->p, m, *fe - 1, ifs))
		(*fe)--;
	if (*fe > *fs && xifsat(b->p, m, *fe - 1, ifs)) {
		k = *fe - 1;
		while (k > *fs && xifsws(b->p, m, k - 1, ifs))
			k--;
		for (j = *fs; j < k && !xifsat(b->p, m, j, ifs); j++)
			;
		if (j == k) {
			*fe = k;
			return;
		}
	}
	if (!m)
		return;
	for (j = *fs; j < *fe && !xifsat(b->p, m, j, ifs); j++)
		;
	if (j < *fe)
		while (*fe > *fs && xifsws(b->p, 0, *fe - 1, ifs))
			(*fe)--;
}

/* Read a line from standard input into variables.

   A count given as 0 is not the same as no count: bash takes nothing and
   succeeds, where no count at all reads a whole line. And a count that is
   not a number is bash's error rather than a silent 0.

   A count of 0 reads nothing and succeeds, taking not even a byte from the
   descriptor, so the next command sees all of it.

   `read -N` splits nothing: the whole of what was taken goes to the first
   name, leading and trailing blanks and all, and any further name is left
   empty -- which is what the form is for, and is bash's own behaviour (an
   array gets one element, and with no name at all REPLY gets the lot,
   which the paths below already do). */
int b_read(sh *s, int ac, char **av)
{
	str b;
	long n;
	int i = 1, want = 0, cnt = 0, exact = 0, silent = 0, fd = 0;
	int delim = '\n', eof = 0, rdy, tout = 0, rv, rr = 0;
	long long dl = 0;
	const char *arr = 0, *prompt = 0, *mp;
	sh *ordsh;
	char *ov;
	str m;
	double tmo = -1;
	const char *ifs = sh_ifs(s);
	size_t p = 0, st;
	struct termios sv, raw;
	struct pollfd pq;
	long fv;

	if (!ifs)
		ifs = " \t\n";
	for (; i < ac && av[i][0] == '-' && av[i][1]; i++) {
		const char *f = av[i] + 1;
		int taken = 0;
		while (*f && !taken) {
			char o = *f++;
			if (strchr("pnNtuad", o)) {
				if (*f) {
					ov = (char *)f;
				} else if (i + 1 < ac) {
					ov = av[++i];
				} else {
					lg(HIBR_LERR,
					   "read: -%c needs a value", o);
					return 2;
				}
				taken = 1;
			} else {
				ov = 0;
			}
			switch (o) {
			case 'r':
				rr = 1;
				break;
			case 's':
				silent = 1;
				break;
			case 'p':
				prompt = ov;
				break;
			case 'n':
			case 'N':
				{
					char *e2;
					long v = strtol(ov, &e2, 10);

					if (!*ov || *e2 || v < 0) {
						lg(HIBR_LERR,
						   "read: %s: invalid number",
						   ov);
						return 1;
					}
					want = (int)v;
					cnt = 1;
					exact = o == 'N';
				}
				break;
			case 't':
				{
					char *e3;

					tmo = strtod(ov, &e3);
					if (!*ov || *e3 || tmo < 0 ||
					    ov[strspn(ov, "0123456789.")]) {
						lg(HIBR_LERR,
						   "read: %s: invalid timeout specification",
						   ov);
						return 1;
					}
				}
				break;
			case 'u':
				if (!t_int(ov, &fv) || fv < 0 || fv > INT_MAX) {
					lg(HIBR_LERR, "read: %s: invalid file descriptor specification", ov);
					return 1;
				}
				fd = (int)fv;
				if (fcntl(fd, F_GETFD) < 0) {
					lg(HIBR_LERR, "read: %d: invalid file descriptor: %s", fd, strerror(errno));
					return 1;
				}
				break;
			case 'a':
				arr = ov;
				break;
			case 'd':
				delim = ov[0] ? (unsigned char)ov[0] : 0;
				break;
			default:
				lg(HIBR_LERR, "read: -%c: unknown option", o);
				return 2;
			}
		}
	}
	if (prompt && isatty(fd)) {
		fputs(prompt, stderr);
		fflush(stderr);
	}
	if (tmo > 0)
		dl = bi_ms() + (long long)(tmo * 1000);
	if (tmo >= 0) {
		pq.fd = fd;
		pq.events = POLLIN;
		pq.revents = 0;
		for (;;) {
			long long left = tmo == 0 ? 0 : dl ? dl - bi_ms() : -1;

			if (dl && left < 0)
				left = 0;
			rdy = poll(&pq, 1, tmo > (double)INT_MAX / 1000 ? -1 :
				   (int)(left > INT_MAX ? INT_MAX : left));
			if (rdy >= 0 || errno != EINTR || tr_waitsig(s))
				break;
			lg(HIBR_LTRC, "read -t: a signal with no trap of its own; waiting out the rest");
		}
		if (tmo == 0) {
			lg(HIBR_LDBG, "read -t 0: input %s", rdy > 0 ? "waiting" : "none");
			return rdy > 0 ? 0 : 1;
		}
		if (rdy <= 0) {
			lg(HIBR_LDBG, "read timed out after %g s with nothing, assigning empty", tmo);
			tout = 1;
		}
	}
	if (silent && tcgetattr(fd, &sv) == 0) {
		raw = sv;
		raw.c_lflag &= ~(unsigned)ECHO;
		tcsetattr(fd, TCSADRAIN, &raw);
	} else {
		silent = 0;
	}
	s_init(&b);
	mp = 0;
	ordsh = bi_rdsh;
	bi_rdsh = s;
	if (tout) {
		n = -1;
	} else if (cnt && !want) {
		n = 1;
	} else if (rr) {
		n = bi_rddelim(fd, delim, want, exact, &b, dl, &tout);
	} else {
		s_init(&m);
		n = bi_rdbs(fd, delim, want, exact, &b, &m, dl, &tout);
		if (m.n)
			mp = m.p;
		else if (m.p)
			s_free(&m);
	}
	if (silent)
		tcsetattr(fd, TCSADRAIN, &sv);
	bi_rdsh = ordsh;
	eof = n <= 0;
	rv = tout == 2 ? s->st : tout ? 142 : eof ? HIBR_FAIL : HIBR_OK;
	if (tout)
		lg(HIBR_LDBG, "read timed out after %g s with %zu bytes taken", tmo, b.n);
	if (exact && arr) {
		vec *el = vb_get(s);

		v_add(el, ar_dup(s->xa, b.p ? b.p : "", b.n));
		v_arr(s, arr, el);
		vb_put(s, el);
		s_free(&b);
		if (mp)
			free((char *)mp);
		return rv;
	}
	if (exact && i < ac) {
		if (bi_setk(s, av[i], s->amask ? s->amask[i] : 0,
			    b.p ? b.p : "") != HIBR_OK)
			rv = HIBR_FAIL;
		for (i++; i < ac; i++)
			if (bi_setk(s, av[i], s->amask ? s->amask[i] : 0, "") != HIBR_OK)
				rv = HIBR_FAIL;
		s_free(&b);
		if (mp)
			free((char *)mp);
		return rv;
	}
	if (arr) {
		vec *el = vb_get(s);
		size_t fs, fe;
		while (xifs(b.p, mp, b.n, &p, ifs, &fs, &fe))
			v_add(el, ar_dup(s->xa, b.p + fs, fe - fs));
		v_arr(s, arr, el);
		vb_put(s, el);
		s_free(&b);
		if (mp)
			free((char *)mp);
		return rv;
	}
	if (i >= ac) {
		hibr_set(s, "REPLY", b.p ? b.p : "", 0);
		s_free(&b);
		if (mp)
			free((char *)mp);
		return rv;
	}
	for (; i < ac; i++) {
		size_t fs = b.n, fe = b.n;
		if (i == ac - 1) {
			bi_rdrest(&b, mp, &p, ifs, &fs, &fe);
		} else if (!xifs(b.p, mp, b.n, &p, ifs, &fs, &fe)) {
			fs = fe = b.n;
		}
		st = fs;
		{
			char svc = b.p ? b.p[fe] : 0;
			if (b.p)
				b.p[fe] = 0;
			if (bi_setk(s, av[i], s->amask ? s->amask[i] : 0,
				    b.p ? b.p + st : "") != HIBR_OK)
				rv = HIBR_FAIL;
			if (b.p)
				b.p[fe] = svc;
		}
	}
	s_free(&b);
	if (mp)
		free((char *)mp);
	return rv;
}

/* Evaluate arithmetic expressions for their effect. */
int b_let(sh *s, int ac, char **av)
{
	long v = 0;
	int i;

	if (ac < 2) {
		lg(HIBR_LERR, "usage: let expression...");
		return 2;
	}
	for (i = 1; i < ac; i++)
		v = ax_run(s, av[i]);
	if (s->xerr) {
		s->xerr = 0;
		return HIBR_FAIL;
	}
	return v ? HIBR_OK : HIBR_FAIL;
}

/* Always succeed. */
int b_true(sh *s, int ac, char **av)
{
	(void)s;
	(void)ac;
	(void)av;
	return HIBR_OK;
}

/* Always fail. */
int b_false(sh *s, int ac, char **av)
{
	(void)s;
	(void)ac;
	(void)av;
	return HIBR_FAIL;
}

/* Evaluate a unary test operator. */
int t_one(const char *op, const char *a)
{
	struct stat st;

	if (op[0] != '-' || !op[1] || op[2])
		return -1;
	switch (op[1]) {
	case 'z':
		return *a == 0;
	case 'n':
		return *a != 0;
	case 'e':
		return stat(a, &st) == 0;
	case 'f':
		return stat(a, &st) == 0 && S_ISREG(st.st_mode);
	case 'd':
		return stat(a, &st) == 0 && S_ISDIR(st.st_mode);
	case 'r':
		return access(a, R_OK) == 0;
	case 'w':
		return access(a, W_OK) == 0;
	case 'x':
		return access(a, X_OK) == 0;
	case 's':
		return stat(a, &st) == 0 && st.st_size > 0;
	case 'L':
	case 'h':
		return lstat(a, &st) == 0 && S_ISLNK(st.st_mode);
	case 'a':
		return stat(a, &st) == 0;
	case 'b':
		return stat(a, &st) == 0 && S_ISBLK(st.st_mode);
	case 'c':
		return stat(a, &st) == 0 && S_ISCHR(st.st_mode);
	case 'p':
		return stat(a, &st) == 0 && S_ISFIFO(st.st_mode);
	case 'S':
		return stat(a, &st) == 0 && S_ISSOCK(st.st_mode);
	case 'g':
		return stat(a, &st) == 0 && (st.st_mode & S_ISGID) != 0;
	case 'u':
		return stat(a, &st) == 0 && (st.st_mode & S_ISUID) != 0;
	case 'k':
		return stat(a, &st) == 0 && (st.st_mode & S_ISVTX) != 0;
	case 'O':
		return stat(a, &st) == 0 && st.st_uid == geteuid();
	case 'G':
		return stat(a, &st) == 0 && st.st_gid == getegid();
	case 'N':
		return stat(a, &st) == 0 && st.st_mtime > st.st_atime;
	case 't':
		return isatty((int)strtol(a, 0, 10));
	case 'o': {
		int on = lg_sh ? sh_optget(lg_sh, a) : -1;

		return on > 0;
	}
	case 'R': {
		var *v = lg_sh ? v_find(lg_sh, a) : 0;

		return v && (v->at & A_REF) != 0;
	}
	case 'v':
		if (lg_sh && isdigit((unsigned char)*a)) {
			long pn;

			return t_int(a, &pn) && pn >= 0 && pn <= lg_sh->ac;
		}
		return lg_sh && t_isset(lg_sh, a, 0);
	}
	return -1;
}

/* Say whether a word is a unary test operator. */
int t_isun(const char *w)
{
	return w[0] == '-' && w[1] && !w[2] &&
	       strchr("znefdrwxsLhabcpSgukOGNtoRv", w[1]) != 0;
}

/* Read a test operand as an integer, as bash's test does: any white space
   before it, blanks after, a sign, decimal digits, nothing else and nothing
   too large. */
int t_int(const char *a, long *v)
{
	char *end;

	while (*a == ' ' || (*a >= '\t' && *a <= '\r'))
		a++;
	if (!*a || ((*a == '-' || *a == '+') && !isdigit((unsigned char)a[1])) ||
	    (*a != '-' && *a != '+' && !isdigit((unsigned char)*a)))
		return 0;
	errno = 0;
	*v = strtol(a, &end, 10);
	if (errno == ERANGE)
		return 0;
	while (*end == ' ' || *end == '\t')
		end++;
	return *end == 0;
}

/* Whether a variable or an element is set, for test -v and [[ -v ]]: a
   subscript is read as bi_keys reads one, quoted keys literal by mk, and a
   scalar is its own element 0 as it is to an expansion. */
int t_isset(sh *s, const char *w, const char *mk)
{
	vec *ks = vb_get(s);
	char *nm = ar_dup(s->xa, w, strlen(w)), *br, *ke;
	int set;

	br = bi_keys(s, nm, mk, ks, &ke);
	set = br ? xgetset(s, nm, (char **)ks->p, (int)ks->n) != 0 :
		   v_find(s, nm) != 0;
	vb_put(s, ks);
	return set;
}

/* Compare two integers under a numeric test operator: -1 when op is not
   one. */
int t_cmp(long x, const char *op, long y)
{
	if (op[0] != '-' || !op[1] || !op[2] || op[3])
		return -1;
	switch (op[1] << 8 | op[2]) {
	case 'e' << 8 | 'q':
		return x == y;
	case 'n' << 8 | 'e':
		return x != y;
	case 'l' << 8 | 't':
		return x < y;
	case 'l' << 8 | 'e':
		return x <= y;
	case 'g' << 8 | 't':
		return x > y;
	case 'g' << 8 | 'e':
		return x >= y;
	}
	return -1;
}

/* Say whether a word is a binary test operator. */
int t_isbin(const char *w)
{
	static const char *b[] = { "=", "==", "!=", "<", ">", "-eq", "-ne", "-lt",
				   "-le", "-gt", "-ge", "-ef", "-nt", "-ot", 0 };
	int i;

	for (i = 0; b[i]; i++)
		if (!strcmp(w, b[i]))
			return 1;
	return 0;
}

/* Evaluate a binary test operator: -1 when op is not one, -2 when a
   numeric comparison was given something that is not an integer, which
   has already been said (Gitea #453). */
int t_two(const char *a, const char *op, const char *b)
{
	long x, y;
	int r;

	if (!strcmp(op, "=") || !strcmp(op, "=="))
		return !strcmp(a, b);
	if (!strcmp(op, "!="))
		return strcmp(a, b) != 0;
	if (!strcmp(op, "<"))
		return strcmp(a, b) < 0;
	if (!strcmp(op, ">"))
		return strcmp(a, b) > 0;
	if (!strcmp(op, "-ef") || !strcmp(op, "-nt") || !strcmp(op, "-ot"))
		return cx_files(a, op, b);
	if (!t_int(a, &x) || !t_int(b, &y)) {
		if (t_cmp(0, op, 0) < 0)
			return -1;
		lg(HIBR_LERR, "test: %s: integer expression expected",
		   t_int(a, &x) ? b : a);
		return -2;
	}
	r = t_cmp(x, op, y);
	return r;
}

/* Evaluate a primary: a negation, a parenthesised group, or a comparison. */
int tx_prim(tex *t)
{
	int r;

	if (t->i >= t->n) {
		t->err = 1;
		return 0;
	}
	if (!strcmp(t->v[t->i], "!")) {
		t->i++;
		return !tx_prim(t);
	}
	if (!strcmp(t->v[t->i], "(")) {
		t->i++;
		r = tx_or(t);
		if (t->i >= t->n || strcmp(t->v[t->i], ")")) {
			t->err = 1;
			return 0;
		}
		t->i++;
		return r;
	}
	if (t->i + 2 < t->n && t_isbin(t->v[t->i + 1])) {
		r = t_two(t->v[t->i], t->v[t->i + 1], t->v[t->i + 2]);
		t->i += 3;
		if (r < 0)
			t->err = r == -2 ? 2 : 1;
		return r > 0;
	}
	if (t_isun(t->v[t->i]) && t->i + 1 < t->n) {
		r = t_one(t->v[t->i], t->v[t->i + 1]);
		t->i += 2;
		if (r < 0)
			t->err = 1;
		return r > 0;
	}
	r = *t->v[t->i] != 0;
	t->i++;
	return r;
}

/* Evaluate a sequence of primaries joined by -a. */
int tx_and(tex *t)
{
	int r;

	if (++t->d > HIBR_DEPTH) {
		t->err = 1;
		return 0;
	}
	r = tx_prim(t);
	while (!t->err && t->i < t->n && !strcmp(t->v[t->i], "-a")) {
		t->i++;
		r = tx_prim(t) && r;
	}
	t->d--;
	return r;
}

/* Evaluate a sequence of and-groups joined by -o. */
int tx_or(tex *t)
{
	int r;

	if (++t->d > HIBR_DEPTH) {
		t->err = 1;
		return 0;
	}
	r = tx_and(t);
	while (!t->err && t->i < t->n && !strcmp(t->v[t->i], "-o")) {
		t->i++;
		r = tx_and(t) || r;
	}
	t->d--;
	return r;
}

/* Evaluate a conditional expression, POSIX argument counts then a grammar. */
int b_test(sh *s, int ac, char **av)
{
	int r = -1;
	tex t;

	(void)s;
	if (ac && !strcmp(av[0], "[")) {
		if (ac < 2 || strcmp(av[ac - 1], "]")) {
			lg(HIBR_LERR, "[: missing ]");
			return 2;
		}
		ac--;
	}
	if (ac == 1)
		return HIBR_FAIL;
	if (ac == 2)
		return *av[1] ? HIBR_OK : HIBR_FAIL;
	if (ac == 3) {
		if (!strcmp(av[1], "!"))
			return *av[2] ? HIBR_FAIL : HIBR_OK;
		r = t_one(av[1], av[2]);
	} else if (ac == 4) {
		r = t_two(av[1], av[2], av[3]);
		if (r == -2)
			return 2;
		if (r < 0 && !strcmp(av[1], "!"))
			r = t_one(av[2], av[3]) < 0 ? -1 :
			    !t_one(av[2], av[3]);
		else if (r < 0 && !strcmp(av[1], "(") && !strcmp(av[3], ")"))
			return *av[2] ? HIBR_OK : HIBR_FAIL;
	} else if (ac == 5) {
		if (!strcmp(av[1], "!") && t_isbin(av[3])) {
			r = t_two(av[2], av[3], av[4]);
			r = r < 0 ? r : !r;
		}
		else if (!strcmp(av[1], "(") && !strcmp(av[4], ")"))
			r = t_two(av[2], av[3], av[4]);
	}
	if (r == -2)
		return 2;
	if (r < 0 && ac > 3) {
		t.v = av + 1;
		t.n = ac - 1;
		t.i = 0;
		t.err = 0;
		t.d = 0;
		r = tx_or(&t);
		if (t.err == 2)
			r = -2;
		else if (t.err || t.i != t.n)
			r = -1;
	}
	if (r == -2)
		return 2;
	if (r < 0) {
		lg(HIBR_LERR, "test: bad expression");
		return 2;
	}
	return r ? HIBR_OK : HIBR_FAIL;
}

/* Run its arguments as a command. */
int b_eval(sh *s, int ac, char **av)
{
	str b;
	int i;

	if (ex_deep(s, "eval", 0))
		return 1;
	s_init(&b);
	for (i = 1; i < ac; i++) {
		if (i > 1)
			s_ch(&b, ' ');
		s_cat(&b, av[i]);
	}
	if (b.n)
		hibr_run(s, b.p);
	s_free(&b);
	return s->st;
}

/* Replace the shell with a program. */
int b_exec(sh *s, int ac, char **av)
{
	char *path, *a0 = 0, *nm, **argv, *none[1] = { 0 };
	char **env, **pv;
	int i = 1, login = 0, clean = 0, r;
	size_t n, pn;

	while (i < ac && av[i][0] == '-' && av[i][1]) {
		if (!strcmp(av[i], "--")) {
			i++;
			break;
		}
		n = strspn(av[i] + 1, "cl");
		if (av[i][1 + n] == 0 ||
		    (av[i][1 + n] == 'a' && av[i][2 + n] == 0 && i + 1 < ac)) {
			login |= memchr(av[i] + 1, 'l', n) != 0;
			clean |= memchr(av[i] + 1, 'c', n) != 0;
			if (av[i][1 + n] == 'a')
				a0 = av[++i];
		} else {
			lg(HIBR_LERR, "exec: %s: invalid option", av[i]);
			lg(HIBR_LERR, "usage: exec [-cl] [-a name] [command [args]]");
			return 2;
		}
		i++;
	}
	if (i >= ac)
		return HIBR_OK;
	path = findx(s, av[i]);
	if (!path && strchr(av[i], '/'))
		return b_execfail(s, ex_why(av[i], "exec"));
	if (!path) {
		lg(HIBR_LERR, "exec: %s: command not found", av[i]);
		return b_execfail(s, HIBR_NOCMD);
	}
	pv = av + i;
	if ((s->sopt & O_PLAN) && !pl_prog(s, &pv, path)) {
		free(path);
		return HIBR_FAIL;
	}
	for (pn = 0; pv[pn]; pn++)
		;
	nm = a0 ? a0 : av[i];
	n = strlen(nm);
	argv = xm(sizeof *argv * (pn + 1));
	memcpy(argv, pv, sizeof *argv * (pn + 1));
	argv[0] = xm(n + 2);
	argv[0][0] = '-';
	memcpy(argv[0] + login, nm, n + 1);
	lg(HIBR_LDBG, "exec %s as %s%s", path, argv[0], clean ? ", no environment" : "");
	env = clean ? none : v_envp(s, 0);
	fflush(0);
	exhook_run(s);
	fflush(0);
	execve(path, argv, env);
	ex_noshebang(s, path, argv, env);
	r = errno;
	lg(HIBR_LERR, "exec: %s: %s", path, strerror(r));
	if (env != none)
		envfree(env);
	free(argv[0]);
	free(argv);
	free(path);
	return b_execfail(s, r == ENOENT ? HIBR_NOCMD : HIBR_NOEXEC);
}

/* exec could not run its command: a non-interactive shell ends there with
   the status, as POSIX and bash have it, unless execfail is on; an
   interactive one goes on (Gitea #449). */
int b_execfail(sh *s, int rc)
{
	if (!s->it && !(s->sopt & O_EXECFAIL)) {
		s->st = rc;
		s->quit = 1;
		if (s->trap && s->trap[0]) {
			lg(HIBR_LDBG, "a failed exec ends the shell without its exit trap, as bash's does");
			free(s->trap[0]);
			s->trap[0] = 0;
		}
	}
	return rc;
}

/* strict [off] [functions|vars|expansion]... -- turn checks on, or off,
   for the file this runs in; strict -p lists the ones that are on. */
int b_strict(sh *s, int ac, char **av)
{
	static const char *nm[] = { "functions", "vars", "expansion", 0 };
	int on = 1, fl = 0, i, j;
	sfe *e = 0;
	size_t k;

	for (k = 0; k < s->sf.n; k++)
		if (((sfe *)s->sf.p[k])->src == s->src)
			e = (sfe *)s->sf.p[k];
	if (ac == 2 && !strcmp(av[1], "-p")) {
		for (j = 0; nm[j]; j++)
			if (e && (e->fl & (1 << j)))
				printf("%s\n", nm[j]);
		return HIBR_OK;
	}
	for (i = 1; i < ac; i++) {
		if (!strcmp(av[i], "off")) {
			on = 0;
			continue;
		}
		for (j = 0; nm[j] && strcmp(av[i], nm[j]); j++)
			;
		if (!nm[j]) {
			lg(HIBR_LERR, "strict: %s: not a check -- functions, vars "
			   "or expansion", av[i]);
			return 2;
		}
		fl |= 1 << j;
	}
	if (!fl)
		fl = SF_FN | SF_VAR | SF_EXP;
	if (!e) {
		e = xm(sizeof *e);
		memset(e, 0, sizeof *e);
		e->src = s->src;
		v_add(&s->sf, e);
	}
	if (on)
		e->fl |= fl;
	else
		e->fl &= ~fl;
	lg(HIBR_LDBG, "strict: %s now %d", sh_where(s), e->fl);
	sh_sfl(s);
	return HIBR_OK;
}

/* Read and execute a file in the current shell.

   A scheme whose module says it reads something already here is opened the
   way every other reader opens one, so a library can come out of a mounted
   archive -- the thing ADR 0041 deferred and ADR 0043 takes. net_sch asks
   that flag and nothing else: `source` runs what it reads, and the http
   module registers a scheme too, so every scheme would have made this a
   one-word way to execute bytes off the network. Refused under a dry run,
   because a scheme's own open function is arbitrary C -- checked here
   rather than in pl_redir, which calls every scheme a connection, true of
   a socket and wrong about a tarball. That branch cannot be reached today,
   since `mod` and `need` both refuse under a plan so nothing ever
   registers a scheme there; it costs one test of a flag and is kept for
   the day that changes.

   fclose below takes the descriptor with it; only a failed fdopen leaves
   it ours to close.

   A scheme that has not said it is local is refused by name: falling
   through to fopen would report a thing that plainly exists as missing. */
int b_src(sh *s, int ac, char **av)
{
	FILE *f;
	str b;
	char *buf;
	char **oav = 0;
	size_t n;
	int oret, oac = 0, oavo = 0, pos = ac > 2;
	const char *osrc;
	char *path;
	unsigned oln;
	size_t osd;

	if (ac < 2) {
		lg(HIBR_LERR, "source: filename required");
		return HIBR_FAIL;
	}
	if (ex_deep(s, "source", 0))
		return 1;
	path = strchr(av[1], '/') ? 0 : findr(s, av[1]);
	if (net_sch(s, av[1])) {
		int sfd;

		if (s->sopt & O_PLAN) {
			pl_note(s, "would source %s through a scheme", av[1]);
			free(path);
			return HIBR_FAIL;
		}
		sfd = net_open(s, av[1]);
		if (sfd < 0) {
			lg(HIBR_LERR, "source: %s: the scheme did not open it",
			   av[1]);
			free(path);
			return HIBR_FAIL;
		}
		f = fdopen(sfd, "r");
		if (!f)
			close(sfd);
	} else {
		const char *sn = net_schnm(s, av[1]);

		if (sn) {
			lg(HIBR_LERR, "source: %s: the %s scheme may connect, "
			   "and source runs what it reads", av[1], sn);
			free(path);
			return HIBR_FAIL;
		}
		f = fopen(path ? path : av[1], "r");
	}
	if (!f) {
		lg(HIBR_LERR, "source: %s: %s", av[1], strerror(errno));
		free(path);
		return HIBR_FAIL;
	}
	s_init(&b);
	buf = xm(HIBR_IOCH);
	while ((n = fread(buf, 1, HIBR_IOCH, f)) > 0)
		s_add(&b, buf, n);
	free(buf);
	fclose(f);
	oret = s->ret;
	osrc = s->src;
	oln = s->ln;
	s->ln = 0;
	osd = s->srcdep;
	s->srcdep = s->scope.n;
	s->src = sr_name(s, path ? path : av[1]);
	if (s->sf.n)
		sh_sfl(s);
	free(path);
	if (pos) {
		lg(HIBR_LDBG, "source: %d positional arguments for %s", ac - 2,
		   av[1]);
		oav = s->av;
		oac = s->ac;
		oavo = s->avo;
		s->av = av + 2;
		s->ac = ac - 2;
		s->avo = 0;
	}
	if ((s->sopt & O_CHECK) && sh_check(s, b.p ? b.p : ""))
		lg(HIBR_LDBG, "source: %s not run, it does not parse", s->src);
	else {
		ex_srcs++;
		ex_fnpush(s, "source", 0);
		hibr_run(s, b.p ? b.p : "");
		ex_fnpop(s, 0);
		ex_srcs--;
	}
	if (pos) {
		if (s->avo && s->av) {
			int i;
			for (i = 0; i < s->ac; i++)
				free(s->av[i]);
			free(s->av);
		}
		s->av = oav;
		s->ac = oac;
		s->avo = oavo;
	}
	s->ret = oret;
	s->src = osrc;
	s->ln = oln;
	s->srcdep = osd;
	if (s->sf.n)
		sh_sfl(s);
	s_free(&b);
	return s->st;
}

/* Every file a name finds along PATH, for type -a. */
void ty_all(sh *s, const char *nm, vec *out)
{
	const char *p = hibr_get(s, "PATH"), *q;
	struct stat st;
	str b;
	size_t n;

	if (strchr(nm, '/')) {
		if (!access(nm, X_OK) && !stat(nm, &st) && !S_ISDIR(st.st_mode))
			v_add(out, xs(nm));
		return;
	}
	if (!p)
		return;
	for (;;) {
		q = strchr(p, ':');
		n = q ? (size_t)(q - p) : strlen(p);
		s_init(&b);
		s_add(&b, n ? p : ".", n ? n : 1);
		s_ch(&b, '/');
		s_cat(&b, nm);
		if (!access(b.p, X_OK) && !stat(b.p, &st) && !S_ISDIR(st.st_mode))
			v_add(out, xs(b.p));
		s_free(&b);
		if (!q)
			break;
		p = q + 1;
	}
}

/* Say what each name is, through the resolver command -v uses: -t the kind
   alone, -p or -P the file it runs, -a every match, -f leaving functions
   out, as bash's type does (Gitea #458). */
int b_type(sh *s, int ac, char **av)
{
	static const char *kw[] = { "", "alias", "keyword", "function",
				    "builtin", "builtin", "file" };
	int i = 1, rc = HIBR_OK, t = 0, pp = 0, all = 0, nofn = 0, k;
	char *p;
	const char *f;
	size_t j;

	for (; i < ac && av[i][0] == '-' && av[i][1]; i++) {
		if (!strcmp(av[i], "--")) {
			i++;
			break;
		}
		for (f = av[i] + 1; *f; f++) {
			if (*f == 't')
				t = 1;
			else if (*f == 'p')
				pp = pp ? pp : 1;
			else if (*f == 'P')
				pp = 2;
			else if (*f == 'a')
				all = 1;
			else if (*f == 'f')
				nofn = 1;
			else {
				lg(HIBR_LERR, "type: -%c: invalid option", *f);
				return 2;
			}
		}
	}
	for (; i < ac; i++) {
		vec files = { 0, 0, 0 };

		k = nm_kind(s, av[i], nofn, &p);
		if (pp == 2 || (all && (pp || t || k != NK_NONE)))
			ty_all(s, av[i], &files);
		if (pp == 2 && !all && files.n > 1)
			files.n = 1;
		if (pp) {
			if (pp == 1 && k != NK_FILE) {
				if (k == NK_NONE)
					rc = HIBR_FAIL;
				free(p);
				v_free(&files);
				continue;
			}
			if (!all && pp == 1 && p) {
				printf("%s\n", p);
			} else {
				for (j = 0; j < files.n; j++)
					printf("%s\n", (char *)files.p[j]);
			}
			if (pp == 2 && !files.n)
				rc = HIBR_FAIL;
		} else if (k == NK_NONE) {
			if (!t)
				lg(HIBR_LERR, "type: %s: not found", av[i]);
			rc = HIBR_FAIL;
		} else if (t) {
			printf("%s\n", kw[k]);
			if (all)
				for (j = k == NK_FILE ? 1 : 0; j < files.n; j++)
					printf("file\n");
		} else {
			if (k == NK_ALIAS)
				printf("%s is aliased to `%s'\n", av[i], al_get(s, av[i]));
			else if (k == NK_KEYWORD)
				printf("%s is a shell keyword\n", av[i]);
			else if (k == NK_FUNC)
				printf("%s is a function\n", av[i]);
			else if (k == NK_MODBI)
				printf("%s is a module builtin\n", av[i]);
			else if (k == NK_BUILTIN)
				printf("%s is a shell builtin\n", av[i]);
			else
				printf("%s is %s\n", av[i], p);
			if (all)
				for (j = k == NK_FILE ? 1 : 0; j < files.n; j++)
					printf("%s is %s\n", av[i], (char *)files.p[j]);
		}
		for (j = 0; j < files.n; j++)
			free(files.p[j]);
		v_free(&files);
		free(p);
	}
	return rc;
}

/* Manage loadable modules. */
int b_mod(sh *s, int ac, char **av)
{
	if (ac < 2) {
		lg(HIBR_LERR, "usage: mod load <path|name> | "
			      "mod drop <name|all> | mod list | mod avail | "
			      "mod find <builtin>");
		return HIBR_FAIL;
	}
	if ((s->sopt & O_PLAN) && (!strcmp(av[1], "load") || !strcmp(av[1], "drop")) &&
	    !(!strcmp(av[1], "load") && ac > 2 && pl_pure(av[2]))) {
		pl_note(s, "would %s module %s", av[1], ac > 2 ? av[2] : "");
		return HIBR_FAIL;
	}
	if (!strcmp(av[1], "load")) {
		if (ac < 3) {
			lg(HIBR_LERR, "mod load: path required");
			return HIBR_FAIL;
		}
		return m_load(s, av[2]);
	}
	if (!strcmp(av[1], "drop")) {
		if (ac < 3) {
			lg(HIBR_LERR, "mod drop: name required, or 'all'");
			return HIBR_FAIL;
		}
		if (!strcmp(av[2], "all")) {
			int n = m_dropall(s);
			str t;
			s_init(&t);
			s_num(&t, (long)n);
			hibr_ret(s, t.p);
			if (!s->bind)
				printf("dropped %d module%s\n", n,
				       n == 1 ? "" : "s");
			s_free(&t);
			return HIBR_OK;
		}
		return m_drop(s, av[2]);
	}
	if (!strcmp(av[1], "list")) {
		if (ac > 2 && !strcmp(av[2], "-a")) {
			m_avail(s);
			return HIBR_OK;
		}
		m_list(s);
		return HIBR_OK;
	}
	if (!strcmp(av[1], "avail")) {
		m_avail(s);
		return HIBR_OK;
	}
	if (!strcmp(av[1], "find")) {
		if (ac < 3) {
			lg(HIBR_LERR, "mod find: builtin name required");
			return HIBR_FAIL;
		}
		return m_findbi(s, av[2]);
	}
	lg(HIBR_LERR, "mod: %s: unknown subcommand", av[1]);
	return HIBR_FAIL;
}

/* Say what this script cannot run without. Each name is an interface some
   module offers, or a module; the first that cannot be found stops the
   script's dependencies from being met and says which one. */
int b_need(sh *s, int ac, char **av)
{
	int i;

	if (ac < 2) {
		lg(HIBR_LERR, "usage: need name...");
		return 2;
	}
	if (s->sopt & O_PLAN) {
		for (i = 1; i < ac; i++)
			if (!pl_pure(av[i])) {
				pl_note(s, "would load the module that provides %s",
					av[i]);
				return HIBR_FAIL;
			}
	}
	for (i = 1; i < ac; i++) {
		if (m_need(s, av[i]) == HIBR_OK) {
			lg(HIBR_LDBG, "need %s: met", av[i]);
			continue;
		}
		lg(HIBR_LERR, "need: %s: nothing offers it", av[i]);
		return HIBR_FAIL;
	}
	return HIBR_OK;
}

/* Name this script to whatever is running it, say what it is for, and say
   which version of itself it is. The version is the app's own, not the
   release of hibr it last changed in -- the catalogue carried the latter
   and nobody could tell from `0.99.126` whether an app was new, mature or
   abandoned (Gitea #218). */
int b_app(sh *s, int ac, char **av)
{
	if (ac < 2) {
		lg(HIBR_LERR, "usage: app name [description] [version]");
		return 2;
	}
	hibr_set(s, "APP_NAME", av[1], 0);
	hibr_set(s, "APP_DESC", ac > 2 ? av[2] : "", 0);
	hibr_set(s, "APP_VER", ac > 3 ? av[3] : "", 0);
	lg(HIBR_LDBG, "app %s declared", av[1]);
	return HIBR_OK;
}

/* Quote a value to read back as itself: as declare -p writes it, "..."
   with a backslash before " $ ` and \, or as set writes it, bare when
   every byte is safe and '...' when not; $'...' either way for a control
   character. */
void b_qval(sh *s, str *o, const char *v, int set)
{
	const char *p;

	for (p = v; *p; p++)
		if ((unsigned char)*p < 32 || (unsigned char)*p == 127)
			break;
	if (*p) {
		s_cat(o, xquote(s, v, 0));
		return;
	}
	if (set) {
		for (p = v; *p && xqsafe((unsigned char)*p, p == v); p++)
			;
		s_cat(o, !*p ? v : xquote(s, v, 0));
		return;
	}
	s_ch(o, '"');
	for (p = v; *p; p++) {
		if (strchr("\"$`\\", *p))
			s_ch(o, '\\');
		s_ch(o, *p);
	}
	s_ch(o, '"');
}

/* A key inside [...]: a word bare in a -A map, digits bare in either, and
   anything else quoted, since an unquoted word under -a is arithmetic
   everywhere but inside (...). */
void b_qkey(sh *s, str *o, const char *k, int assoc)
{
	const char *p;

	for (p = k; *p; p++)
		if (assoc ? !xqsafe((unsigned char)*p, p == k)
			  : !isdigit((unsigned char)*p))
			break;
	if (*k && !*p)
		s_cat(o, k);
	else
		b_qval(s, o, k, 0);
}

/* True for an entry that is a map, an empty one included. */
int b_emap(ent *e)
{
	return e->map || e->ty == J_OBJ || e->ty == J_ARR;
}

/* A map with no map in it, as one (...) list. bash ends a -A list with a
   space before the parenthesis, and so does this, so a one-key listing is
   bash's byte for byte. */
void b_mflat(sh *s, str *o, ent *m, int assoc)
{
	ent *e;

	s_ch(o, '(');
	for (e = m; e; e = e->nx) {
		s_ch(o, '[');
		b_qkey(s, o, e->k, assoc);
		s_cat(o, "]=");
		b_qval(s, o, e->s ? e->s : "", 0);
		if (e->nx || assoc)
			s_ch(o, ' ');
	}
	s_ch(o, ')');
}

/* A map holding maps has no (...) form, so each value under it is one
   assignment a line, m["a"]["b"]="v", which hibr reads back. An empty map
   inside one has no assignment at all and is left out. */
void b_mleaf(sh *s, str *o, str *path, ent *m, int set)
{
	size_t n = path->n;
	ent *e;

	for (e = m; e; e = e->nx) {
		s_ch(path, '[');
		b_qval(s, path, e->k, 0);
		s_ch(path, ']');
		if (b_emap(e)) {
			b_mleaf(s, o, path, e->map, set);
		} else {
			s_add(o, path->p, path->n);
			s_ch(o, '=');
			b_qval(s, o, e->s ? e->s : "", set);
			s_ch(o, '\n');
		}
		path->n = n;
		path->p[n] = 0;
	}
}

/* A variable's attributes as bash names them, in bash's order -- a A i n r
   x l u -- for declare -p and ${x@a} alike. */
void b_flags(var *v, str *f)
{
	if (v->am)
		s_ch(f, v->at & A_ASSOC ? 'A' : 'a');
	if (v->at & A_INT)
		s_ch(f, 'i');
	if (v->at & A_REF)
		s_ch(f, 'n');
	if (v->ro)
		s_ch(f, 'r');
	if (v->ex)
		s_ch(f, 'x');
	if (v->at & A_LOW)
		s_ch(f, 'l');
	if (v->at & A_UPP)
		s_ch(f, 'u');
}

/* One variable the way declare -p states it, attributes and all, or with
   set the way set lists it, name=value and nothing else. */
void b_decl1(sh *s, var *v, str *o, int set)
{
	const char *ty = v_tyname(v->at);
	str f, path;
	ent *e;
	int nest = 0;

	s_init(&f);
	b_flags(v, &f);
	if (!set && *ty) {
		s_cat(o, "declare ");
		if (f.n) {
			s_ch(o, '-');
			s_cat(o, f.p);
			s_ch(o, ' ');
		}
		s_cat(o, ty);
		s_ch(o, ' ');
	} else if (!set) {
		s_cat(o, "declare -");
		s_cat(o, f.n ? f.p : "-");
		s_ch(o, ' ');
	}
	s_free(&f);
	s_cat(o, v->k);
	s_ch(o, '=');
	if (!v->am) {
		b_qval(s, o, v->v ? v->v : "", set);
		s_ch(o, '\n');
		return;
	}
	for (e = v->map; e && !nest; e = e->nx)
		nest = b_emap(e);
	if (!nest) {
		b_mflat(s, o, v->map, (v->at & A_ASSOC) != 0);
		s_ch(o, '\n');
		return;
	}
	s_cat(o, "()\n");
	s_init(&path);
	s_cat(&path, v->k);
	b_mleaf(s, o, &path, v->map, set);
	s_free(&path);
}

/* Order two variables by name, for every listing of them. */
int b_vcmp(const void *a, const void *b)
{
	return strcmp((*(var *const *)a)->k, (*(var *const *)b)->k);
}

/* Every variable, or every one exported (1) or readonly (2), sorted by
   name as bash lists them; the table's own order is its hash's. */
void b_vlist(sh *s, str *o, int which, int set)
{
	vec l;
	size_t j;
	var *v;

	memset(&l, 0, sizeof l);
	for (j = 0; j < s->tsz; j++)
		for (v = s->tab[j]; v; v = v->nx)
			if (!(which == 1 && !v->ex) && !(which == 2 && !v->ro))
				v_add(&l, v);
	if (l.n)
		qsort(l.p, l.n, sizeof *l.p, b_vcmp);
	for (j = 0; j < l.n; j++)
		b_decl1(s, (var *)l.p[j], o, set);
	v_free(&l);
}

/* A listing goes to the screen, or into a bound slot and nowhere else --
   printed while a slot was bound, it landed in the middle of a full-screen
   program and left the variable empty (Gitea #167, #269). */
void b_out(sh *s, str *o)
{
	if (s->bind)
		m_bound(s, o);
	else if (o->n)
		fputs(o->p, stdout);
}

/* Order two functions by name, for declare -f and -F. */
int fn_cmp(const void *a, const void *b)
{
	return strcmp((*(node *const *)a)->s, (*(node *const *)b)->s);
}

/* Print functions: their definitions as written (-f), or declare -f lines
   naming them (-F); every one, sorted, or just those named. */
int b_declf(sh *s, int full, int ac, char **av, int i, str *o)
{
	vec l;
	node *f;
	size_t j;
	int rc = HIBR_OK, all = i >= ac;

	memset(&l, 0, sizeof l);
	if (all) {
		for (j = 0; j < s->fns.n; j++)
			v_add(&l, s->fns.p[j]);
		if (l.n)
			qsort(l.p, l.n, sizeof *l.p, fn_cmp);
	} else {
		for (; i < ac; i++) {
			f = fn_find(s, av[i]);
			if (f)
				v_add(&l, f);
			else
				rc = HIBR_FAIL;
		}
	}
	for (j = 0; j < l.n; j++) {
		f = (node *)l.p[j];
		if (full)
			s_cat(o, f->tx ? f->tx : f->s);
		else if (all) {
			s_cat(o, "declare -f ");
			s_cat(o, f->s);
		} else
			s_cat(o, f->s);
		s_ch(o, '\n');
	}
	v_free(&l);
	return rc;
}

/* declare and typeset: set attributes and types on names, or list them. */
int b_decl(sh *s, int ac, char **av)
{
	unsigned at = 0, unat = 0, code;
	int i = 1, ro = 0, ex = 0, unex = 0, pr = 0, map = 0, glob = 0, n = 0;
	int fn = 0;
	char *q;
	var *v;

	for (; i < ac && (av[i][0] == '-' || av[i][0] == '+') && av[i][1];
	     i++) {
		char *f;
		if (!strcmp(av[i], "--")) {
			i++;
			break;
		}
		if (av[i][0] == '+') {
			for (f = av[i] + 1; *f; f++) {
				switch (*f) {
				case 'x': unex = 1; break;
				case 'i': unat |= A_INT; break;
				case 'n': unat |= A_REF; break;
				case 'l': unat |= A_LOW; break;
				case 'u': unat |= A_UPP; break;
				case 'g': break;
				case 'r':
					lg(HIBR_LERR, "declare: +r: a readonly variable stays readonly");
					return HIBR_FAIL;
				default:
					lg(HIBR_LERR, "declare: +%c: invalid option", *f);
					return 2;
				}
			}
			continue;
		}
		for (f = av[i] + 1; *f; f++) {
			switch (*f) {
			case 'i': at |= A_INT; break;
			case 'n': at |= A_REF; break;
			case 'l': at = (at & ~A_UPP) | A_LOW; break;
			case 'u': at = (at & ~A_LOW) | A_UPP; break;
			case 'r': ro = 1; break;
			case 'x': ex = 1; break;
			case 'a': map = 1; break;
			case 'A': map = 1; at |= A_ASSOC; break;
			case 'g': glob = 1; break;
			case 'p': pr = 1; break;
			case 'f': fn = 1; break;
			case 'F': fn = 2; break;
			default:
				lg(HIBR_LERR, "declare: -%c: unknown option",
				   *f);
				return 2;
			}
		}
	}
	if (fn) {
		str o;
		s_init(&o);
		n = b_declf(s, fn == 1, ac, av, i, &o);
		b_out(s, &o);
		s_free(&o);
		return n;
	}
	if (i + 1 < ac && (code = v_tycode(av[i]))) {
		at |= code << A_TYSH;
		i++;
	}
	if (pr || i >= ac) {
		str o;
		s_init(&o);
		if (i >= ac)
			b_vlist(s, &o, 0, 0);
		for (; i < ac; i++) {
			v = v_find(s, av[i]);
			if (!v) {
				lg(HIBR_LERR, "declare: %s: not found", av[i]);
				n = 1;
				continue;
			}
			b_decl1(s, v, &o, 0);
		}
		b_out(s, &o);
		s_free(&o);
		return n ? HIBR_FAIL : HIBR_OK;
	}
	for (; i < ac; i++) {
		q = strchr(av[i], '=');
		if (q)
			*q = 0;
		if (!isname(av[i])) {
			lg(HIBR_LERR, "declare: %s: not a valid name", av[i]);
			if (q)
				*q = '=';
			return HIBR_FAIL;
		}
		if (q && (at & A_REF) && q[1] && !b_refok(q + 1)) {
			lg(HIBR_LERR, "declare: `%s': invalid variable name for name reference",
			   q + 1);
			*q = '=';
			n = 1;
			continue;
		}
		if (!glob && s->scope.n) {
			vec *fr = (vec *)s->scope.p[s->scope.n - 1];
			if (asg_hide(s, fr, av[i]) != HIBR_OK) {
				if (q)
					*q = '=';
				return HIBR_FAIL;
			}
			if (q && asg_wasex(fr))
				ex = 1;
			else if (!q && asg_inherit(s, fr, av[i]))
				ex = 1;
		}
		v = v_find(s, av[i]);
		if (!v) {
			hibr_set(s, av[i], "", 0);
			v = v_find(s, av[i]);
		}
		if (v) {
			v->at &= ~unat;
			if (at & A_LOW)
				v->at &= ~A_UPP;
			if (at & A_UPP)
				v->at &= ~A_LOW;
			v->at |= at;
			if (ex) {
				v->ex = 1;
				if (!q && v->v)
					setenv(av[i], v->v, 1);
			}
			if (unex)
				b_unexp(s, av[i]);
			if (map && !v->am)
				v->am = 1;
		}
		if (q && (at & A_REF) && v) {
			lg(HIBR_LDBG, "%s now refers to %s", av[i], q + 1);
			free(v->v);
			v->v = xs(q + 1);
		} else if (q && v_assign(s, av[i], q + 1, ex, 1) != HIBR_OK)
			n = 1;
		if (ro && (v = v_find(s, av[i])))
			v->ro = 1;
		if ((ro || ex) && !glob)
			asg_fix(av[i]);
		else if (ex && glob)
			asg_xkeep(av[i]);
		if (q)
			*q = '=';
	}
	return n ? HIBR_FAIL : HIBR_OK;
}

/* Whether a name reference's target is one: a name, or a name and its
   subscripts, as bash takes it -- `declare -n r=1x` was accepted. */
int b_refok(const char *t)
{
	size_t n = 0;

	while (t[n] && t[n] != '[')
		n++;
	if (!n)
		return 0;
	{
		str w;
		int ok;

		s_init(&w);
		s_add(&w, t, n);
		ok = isname(w.p);
		s_free(&w);
		if (!ok)
			return 0;
	}
	return !t[n] || t[strlen(t) - 1] == ']';
}

/* Make variables readonly, or list the ones that are: -a and -A make the
   name an array, -f a function, as bash's options do (Gitea #457). */
int b_ro(sh *s, int ac, char **av)
{
	int i = 1, n = 0, fnm = 0, map = 0, assoc = 0;
	char *q, *f;
	var *v;

	for (; i < ac && av[i][0] == '-' && av[i][1]; i++) {
		if (!strcmp(av[i], "--")) {
			i++;
			break;
		}
		for (f = av[i] + 1; *f; f++) {
			if (*f == 'f')
				fnm = 1;
			else if (*f == 'a')
				map = 1;
			else if (*f == 'A')
				assoc = map = 1;
			else if (*f != 'p') {
				lg(HIBR_LERR, "readonly: -%c: invalid option", *f);
				lg(HIBR_LERR, "readonly: usage: readonly [-aAf] [name[=value] ...] or readonly -p");
				return 2;
			}
		}
	}
	if (fnm) {
		for (; i < ac; i++) {
			if (!fn_find(s, av[i])) {
				lg(HIBR_LERR, "readonly: %s: not a function", av[i]);
				n = 1;
				continue;
			}
			fn_setro(av[i]);
		}
		return n ? HIBR_FAIL : HIBR_OK;
	}
	if (i >= ac) {
		str o;
		s_init(&o);
		b_vlist(s, &o, 2, 0);
		b_out(s, &o);
		s_free(&o);
		return HIBR_OK;
	}
	for (; i < ac; i++) {
		q = strchr(av[i], '=');
		if (q)
			*q = 0;
		if (!isname(av[i])) {
			lg(HIBR_LERR, "readonly: `%s': not a valid identifier", av[i]);
			if (q)
				*q = '=';
			n = 1;
			continue;
		}
		if (q && v_assign(s, av[i], q + 1, 0, 1) != HIBR_OK)
			n = 1;
		v = v_find(s, av[i]);
		if (!v) {
			hibr_set(s, av[i], "", 0);
			v = v_find(s, av[i]);
		}
		if (v) {
			v->ro = 1;
			if (map && !v->am)
				v->am = 1;
			if (assoc)
				v->at |= A_ASSOC;
		}
		asg_fix(av[i]);
		if (q)
			*q = '=';
	}
	return n ? HIBR_FAIL : HIBR_OK;
}

/* Declare function local variables. */
int b_local(sh *s, int ac, char **av)
{
	vec *fr;
	char *q;
	int i;

	if (!s->scope.n) {
		lg(HIBR_LERR, "local: only valid inside a function");
		return HIBR_FAIL;
	}
	if (ac > 1 && av[1][0] == '-' && av[1][1] && strcmp(av[1], "--"))
		return b_decl(s, ac, av);
	fr = (vec *)s->scope.p[s->scope.n - 1];
	for (i = ac > 1 && !strcmp(av[1], "--") ? 2 : 1; i < ac; i++) {
		q = strchr(av[i], '=');
		if (q)
			*q = 0;
		if (!isname(av[i])) {
			lg(HIBR_LERR, "local: %s: not a valid name", av[i]);
			if (q)
				*q = '=';
			return HIBR_FAIL;
		}
		if (asg_hide(s, fr, av[i]) != HIBR_OK) {
			if (q)
				*q = '=';
			return HIBR_FAIL;
		}
		if (q) {
			hibr_set(s, av[i], q + 1, asg_wasex(fr));
			*q = '=';
		} else
			asg_inherit(s, fr, av[i]);
		lg(HIBR_LTRC, "local %s at depth %lu", av[i],
		   (unsigned long)s->scope.n);
	}
	return HIBR_OK;
}

/* Read lines into an array, one element each.

   A whole file a block at a time, the same reason `read` does it (see
   bi_rddelim): one syscall a byte over a 950 kB file is 948,892 of them. A
   pipe is read a byte at a time only under -n, which may stop part way
   through when nothing can be put back on a pipe; without it mapfile takes
   everything anyway (Gitea #455). A seekable descriptor that stops early
   is seeked to just past the line it stopped on, so whatever reads next
   sees the rest. */
int b_mapfile(sh *s, int ac, char **av)
{
	str b;
	vec *el;
	char c, *buf;
	long got;
	const char *nm = "MAPFILE";
	char *ov;
	long want = 0, skip = 0, origin = 0, seen = 0, k;
	int i = 1, fd = 0, strip = 0, delim = '\n', keep = 0, seek;
	size_t st;

	for (; i < ac && av[i][0] == '-' && av[i][1]; i++) {
		if (!strcmp(av[i], "-t")) {
			strip = 1;
		} else if (!strncmp(av[i], "-n", 2)) {
			ov = bi_oval(ac, av, &i, 1);
			if (!ov)
				return 2;
			if (!t_int(ov, &want) || want < 0) {
				lg(HIBR_LERR, "mapfile: %s: invalid line count", ov);
				return 1;
			}
		} else if (!strncmp(av[i], "-s", 2)) {
			ov = bi_oval(ac, av, &i, 1);
			if (!ov)
				return 2;
			if (!t_int(ov, &skip) || skip < 0) {
				lg(HIBR_LERR, "mapfile: %s: invalid line count", ov);
				return 1;
			}
		} else if (!strncmp(av[i], "-O", 2)) {
			ov = bi_oval(ac, av, &i, 1);
			if (!ov)
				return 2;
			if (!t_int(ov, &origin) || origin < 0) {
				lg(HIBR_LERR, "mapfile: %s: invalid array origin", ov);
				return 1;
			}
			keep = 1;
		} else if (!strncmp(av[i], "-u", 2)) {
			ov = bi_oval(ac, av, &i, 1);
			if (!ov)
				return 2;
			if (!t_int(ov, &k) || k < 0 || k > INT_MAX ||
			    fcntl((int)k, F_GETFD) < 0) {
				lg(HIBR_LERR, "mapfile: %s: invalid file descriptor specification", ov);
				return 1;
			}
			fd = (int)k;
		} else if (!strncmp(av[i], "-d", 2)) {
			ov = bi_oval(ac, av, &i, 1);
			if (!ov)
				return 2;
			delim = ov[0] ? (unsigned char)ov[0] : 0;
		} else {
			lg(HIBR_LERR, "mapfile: %s: unknown option", av[i]);
			return 2;
		}
	}
	if (i < ac)
		nm = av[i];
	el = vb_get(s);
	s_init(&b);
	seek = lseek(fd, 0, SEEK_CUR) != (off_t)-1;
	buf = xm(HIBR_IOCH);
	for (;;) {
		long k;

		got = read(fd, buf, seek || !want ? (size_t)HIBR_IOCH : 1);
		if (got < 0 && errno == EINTR)
			continue;
		if (got < 0)
			lg(HIBR_LDBG, "mapfile: read error on %d: %s, taken as the end, as bash takes it",
			   fd, strerror(errno));
		if (got <= 0)
			break;
		for (k = 0; k < got; k++) {
			c = buf[k];
			if ((unsigned char)c != (unsigned char)delim) {
				s_ch(&b, c);
				continue;
			}
			seen++;
			if (seen <= skip) {
				b.n = 0;
				continue;
			}
			if (!strip)
				s_ch(&b, c);
			v_add(el, ar_dup(s->xa, b.p ? b.p : "", b.n));
			b.n = 0;
			if (want && (long)el->n >= want) {
				if (seek)
					lseek(fd, (off_t)(k + 1 - got),
					      SEEK_CUR);
				got = 0;
				break;
			}
		}
		if (!got)
			break;
	}
	free(buf);
	if (b.n && (!want || (long)el->n < want)) {
		seen++;
		if (seen > skip)
			v_add(el, ar_dup(s->xa, b.p, b.n));
	}
	s_free(&b);
	st = el->n;
	if (keep)
		for (k = 0; k < (long)el->n; k++)
			v_setel(s, nm, origin + k, (const char *)el->p[k]);
	else
		v_arr(s, nm, el);
	vb_put(s, el);
	lg(HIBR_LDBG, "mapfile read %lu elements into %s",
	   (unsigned long)st, nm);
	return HIBR_OK;
}

/* Show or forget where commands were found. */
int b_hash(sh *s, int ac, char **av)
{
	int i = 1, n = 0;
	char *path;
	size_t j;

	for (; i < ac && av[i][0] == '-' && av[i][1]; i++) {
		if (!strcmp(av[i], "-r")) {
			hsh_clear(s, 0);
			return HIBR_OK;
		}
		if (!strcmp(av[i], "-d") && i + 1 < ac) {
			hsh_clear(s, av[++i]);
			continue;
		}
		lg(HIBR_LERR, "hash: %s: unknown option", av[i]);
		return 2;
	}
	if (i >= ac) {
		if (!s->cmds.n) {
			printf("no commands remembered\n");
			return HIBR_OK;
		}
		for (j = 0; j < s->cmds.n; j++) {
			char *e = (char *)s->cmds.p[j];
			char *eq = strchr(e, '=');
			if (!eq)
				continue;
			*eq = 0;
			printf("%-20s %s\n", e, eq + 1);
			*eq = '=';
		}
		return HIBR_OK;
	}
	for (; i < ac; i++) {
		path = findx(s, av[i]);
		if (!path) {
			lg(HIBR_LERR, "hash: %s: not found", av[i]);
			n = 1;
			continue;
		}
		free(path);
	}
	return n ? HIBR_FAIL : HIBR_OK;
}

/* Print the command history. */
int b_hist(sh *s, int ac, char **av)
{
	size_t i;
	int k, ch, bad;
	str b;
	char *ex;

	if (ac > 1 && !strcmp(av[1], "-c")) {
		for (i = 0; i < s->hist.n; i++)
			free(s->hist.p[i]);
		s->hist.n = 0;
		return HIBR_OK;
	}
	if (ac > 1 && !strcmp(av[1], "-s")) {
		s_init(&b);
		for (k = 2; k < ac; k++) {
			if (b.n)
				s_ch(&b, ' ');
			s_cat(&b, av[k]);
		}
		hs_add(s, b.p ? b.p : "");
		s_free(&b);
		return HIBR_OK;
	}
	if (ac > 1 && !strcmp(av[1], "-p")) {
		for (k = 2; k < ac; k++) {
			ex = hx_expand(s, av[k], &ch, &bad);
			if (bad) {
				free(ex);
				return HIBR_FAIL;
			}
			printf("%s\n", ex);
			free(ex);
		}
		return HIBR_OK;
	}
	for (i = 0; i < s->hist.n; i++)
		printf("%5lu  %s\n", (unsigned long)i + 1, (char *)s->hist.p[i]);
	return HIBR_OK;
}

/* List the available builtins. */
int b_help(sh *s, int ac, char **av)
{
	const hibr_bi *b;

	(void)ac;
	(void)av;
	printf("hibr %s builtins:\n", HIBR_VER);
	for (b = bitab; b->nm; b++)
		printf("  %-10s %s\n", b->nm, b->hp ? b->hp : "");
	m_help(s);
	return HIBR_OK;
}

const hibr_bi bitab[] = {
	{ ".", b_src, "run a file in this shell" },
	{ ":", b_true, "succeed" },
	{ "[", b_test, "evaluate a conditional expression" },
	{ "accept", b_accept, "wait for one connection" },
	{ "alias", b_alias, "define or list aliases" },
	{ "app", b_app, "name this script as an app, for whatever runs it" },
	{ "args", b_args, "parse arguments against declared options" },
	{ "arr", b_arr, "array operations" },
	{ "bg", b_bg, "resume a stopped job in the background" },
	{ "break", b_brk, "leave enclosing loops" },
	{ "builtin", b_builtin, "run a builtin, ignoring functions" },
	{ "cd", b_cd, "change directory" },
	{ "command", b_command, "run a command, ignoring functions" },
	{ "connect", b_connect, "open a client connection" },
	{ "continue", b_cont, "restart enclosing loops" },
	{ "coproc", b_coproc, "run a command as a coprocess" },
	{ "declare", b_decl, "declare variables and their attributes" },
	{ "dirs", b_dirs, "show the directory stack" },
	{ "disown", b_disown, "forget a job without signalling it" },
	{ "echo", b_echo, "write arguments" },
	{ "eval", b_eval, "run arguments as a command" },
	{ "exec", b_exec, "replace the shell, or apply redirections" },
	{ "exit", b_exit, "leave the shell" },
	{ "export", b_exp, "mark variables for export" },
	{ "fail", b_fail, "report a failure with a message" },
	{ "false", b_false, "fail" },
	{ "fg", b_fg, "resume a job in the foreground" },
	{ "getopts", b_getopts, "parse option letters" },
	{ "hash", b_hash, "show or forget where commands were found" },
	{ "help", b_help, "list builtins" },
	{ "history", b_hist, "print the command history" },
	{ "jobs", b_jobs, "list active jobs" },
	{ "json", b_json, "parse, query and emit JSON" },
	{ "kill", b_kill, "signal a job or process" },
	{ "let", b_let, "evaluate arithmetic expressions" },
	{ "listen", b_listen, "serve connections, or -b to only bind" },
	{ "local", b_local, "declare function local variables" },
	{ "mapfile", b_mapfile, "read lines into an array" },
	{ "match", b_match, "match a regex and peel out the groups" },
	{ "mkdir", b_mkdir, "make directories" },
	{ "mod", b_mod, "load, drop, list or find modules" },
	{ "mv", b_mv, "move or rename files" },
	{ "need", b_need, "make an interface or module available, or fail" },
	{ "opt", b_opt, "declare an option for args" },
	{ "popd", b_popd, "pop the directory stack" },
	{ "printf", b_printf, "write formatted output" },
	{ "pushd", b_pushd, "push a directory and change to it" },
	{ "pwd", b_pwd, "print the working directory" },
	{ "read", b_read, "read a line into variables" },
	{ "readarray", b_mapfile, "read lines into an array" },
	{ "readonly", b_ro, "make variables readonly" },
	{ "recv", b_recv, "read from a descriptor" },
	{ "ret", b_ret, "produce a value and return" },
	{ "return", b_retf, "return from a function" },
	{ "rm", b_rm, "remove files and directories" },
	{ "rsub", b_rsub, "substitute regex matches" },
	{ "send", b_send, "write to a descriptor" },
	{ "set", b_set, "set options and parameters" },
	{ "shift", b_shift, "drop positional parameters" },
	{ "shopt", b_shopt, "read or set shell options" },
	{ "slowest", b_slowest, "the slowest command since it was armed, for naming a stall" },
	{ "source", b_src, "run a file in this shell" },
	{ "str", b_str, "text operations" },
	{ "strict", b_strict, "refuse, in this file, what is usually a mistake" },
	{ "test", b_test, "evaluate a conditional expression" },
	{ "times", b_times, "the shell's and its children's CPU time" },
	{ "title", b_title, "rename the running process" },
	{ "trap", b_trap, "run a command on a signal or on exit" },
	{ "true", b_true, "succeed" },
	{ "try", b_try, "run a command, catching failure" },
	{ "type", b_type, "describe a command name" },
	{ "typeset", b_decl, "declare variables and their attributes" },
	{ "ulimit", b_ulimit, "read or set a resource limit" },
	{ "umask", b_umask, "show or set the file creation mask" },
	{ "unalias", b_unalias, "remove aliases" },
	{ "unset", b_unset, "remove variables or functions" },
	{ "wait", b_wait, "wait for jobs to finish" },
	HIBR_BI_END
};

/* Compare a name against a builtin table entry. */
int bicmp(const void *k, const void *e)
{
	return strcmp((const char *)k, ((const hibr_bi *)e)->nm);
}

/* Look up a static builtin by name. */
const hibr_bi *bi_find(const char *nm)
{
	size_t n = sizeof bitab / sizeof bitab[0] - 1;

	return (const hibr_bi *)bsearch(nm, bitab, n, sizeof bitab[0], bicmp);
}
