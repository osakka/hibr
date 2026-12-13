#include "pri.h"
#ifdef __GLIBC__
#include <malloc.h>
#endif
#include "../mods/lint.h"
#include <errno.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/utsname.h>
#include <time.h>
#include <unistd.h>
#ifdef __APPLE__
#include <stdint.h>
int _NSGetExecutablePath(char *buf, uint32_t *size);
#endif

volatile sig_atomic_t g_int;

/* Record an interrupt without disturbing the running command. */
void on_int(int sig)
{
	(void)sig;
	g_int = 1;
}

volatile sig_atomic_t g_hup;
extern volatile sig_atomic_t tr_any;

/* The terminal went away: say so, and let the shell leave through
   sh_hupnow, so history is saved and jobs are told (Gitea #468). */
void on_hup(int sig)
{
	(void)sig;
	g_hup = 1;
	tr_any = 1;
}

static int g_login;

/* End an interactive shell for a hangup, wherever it was: jobs told,
   history saved, the logout file of a login shell, and death by the
   signal. Reached from the loop and, through tr_run, from between any two
   commands and from a wait, so a running command or a busy loop does not
   keep a shell alive whose terminal has gone. */
void sh_hupnow(sh *s)
{
	g_hup = 0;
	tr_any = 0;
	lg(HIBR_LDBG, "hangup: leaving");
	sh_hangup(s);
	if (g_login)
		rc_logout(s);
	sh_fini(s);
	fflush(0);
	signal(SIGHUP, SIG_DFL);
	raise(SIGHUP);
	_exit(128 + SIGHUP);
}

/* Leave after a hangup as bash does: every job is sent HUP, a stopped one
   CONT as well so it can act on it, and the shell ends by the signal. */
void sh_hangup(sh *s)
{
	size_t i;
	job *j;

	lg(HIBR_LDBG, "hangup: telling %zu jobs", s->jobs.n);
	for (i = 0; i < s->jobs.n; i++) {
		j = (job *)s->jobs.p[i];
		if (j->state == J_DONE || !j->pgid)
			continue;
		jc_kill(j, SIGHUP);
		if (j->state == J_STOP)
			jc_kill(j, SIGCONT);
	}
}

/* Install interactive signal handling. */
void sig_init(void)
{
	struct sigaction sa;

	tr_wasign(SIGINT);
	tr_wasign(SIGQUIT);
	memset(&sa, 0, sizeof sa);
	sa.sa_handler = on_int;
	sigaction(SIGINT, &sa, 0);
	signal(SIGQUIT, SIG_IGN);
	if (!tr_wasign(SIGHUP)) {
		sa.sa_handler = on_hup;
		sigaction(SIGHUP, &sa, 0);
	}
}

/* Read one line of input, returning heap memory or NULL. */
char *rdline(FILE *f)
{
	str b;
	int c;

	s_init(&b);
	while ((c = fgetc(f)) != EOF) {
		s_ch(&b, c);
		if (c == '\n')
			break;
	}
	if (c == EOF && !b.n) {
		s_free(&b);
		return 0;
	}
	return b.p;
}

/* Hand the current parse arena to long lived storage when needed. */
void recycle(sh *s)
{
	if (s->keep) {
		v_add(&s->held, s->ar);
		s->ar = ar_new(HIBR_ARCH);
		s->keep = 0;
		lg(HIBR_LDBG, "retained parse arena (%lu held)",
		   (unsigned long)s->held.n);
		return;
	}
	ar_reset(s->ar);
	ar_reset(s->xa);
}

/* Report text that ended inside a command, at its last line, with bash's status. */
int sh_eoi(sh *s, const char *src)
{
	const char *c;

	for (lg_ln = 1, c = src; *c; c++)
		lg_ln += *c == '\n';
	lg(HIBR_LERR, "unexpected end of input");
	lg_ln = 0;
	return s->st = 2;
}

/* Hand a parsed script to the lint module, running nothing: 0 clean, 1 found something, 2 unparsed or no linter. */
int sh_explain(sh *s, const char *src)
{
	const li_api *li;
	node *n;
	int more = 0, found;

	n = hibr_parse(s, src, &more);
	if (more)
		return sh_eoi(s, src);
	if (!n)
		return s->st == 2 ? 2 : 0;
	li = (const li_api *)hibr_require(s, "lint", LI_API_VER);
	if (!li) {
		lg(HIBR_LERR, "--explain needs the lint module, which was not found");
		return 2;
	}
	found = li->explain(s, n, src);
	return found ? 1 : 0;
}

static int run_dep;

/* Run each complete command line of a text, or only the first with one set; with rest set, what is left is handed back: 1 unfinished, 2 a syntax error. */
int sh_runx(sh *s, const char *src, const char **rest, int one)
{
	lex l;
	amark m, xm2;
	int okeep = s->keep, kept = 0, part = 0;
	node *n;
	const char *at;

	run_dep++;

	if (rest)
		*rest = 0;
	lx_init(&l, s, src);
	for (;;) {
		m = ar_mark(s->ar);
		xm2 = ar_mark(s->xa);
		lx_next(&l);
		p_nl(&l);
		if (l.tk == T_EOF && !l.err && !l.more)
			break;
		at = l.tkb;
		s->keep = 0;
		n = p_line(&l);
		if (l.more) {
			ar_rel(s->xa, xm2);
			ar_rel(s->ar, m);
			part = 1;
			if (rest)
				*rest = at;
			else
				sh_eoi(s, src);
			break;
		}
		if (l.err) {
			s->st = 2;
			break;
		}
		if (n && !s->noexec)
			ex(s, n);
		/* `set -n` in the line just run stopped the rest of it with
		   s->stop; reading has to go on from here so a syntax error
		   further down is still reported, which is what noexec is
		   for. Only the outermost text clears it: a nested one is an
		   eval, a source or a trap, and `eval "set -n; echo A"; echo
		   B` must stop the caller's list too, as bash does. */
		if ((s->noexec && run_dep == 1) || ex_abline) {
			s->stop = 0;
			ex_abline = 0;
		}
		if (s->keep)
			kept = 1;
		else {
			ar_rel(s->xa, xm2);
			ar_rel(s->ar, m);
		}
		if (l.tk == T_EOF || s->quit || s->stop || s->ret || s->brk ||
		    s->cont)
			break;
		if (one && rest) {
			*rest = l.p < l.e ? l.p : 0;
			break;
		}
	}
	v_free(&l.hq);
	s->keep = kept || okeep;
	run_dep--;
	return l.err ? 2 : part;
}

/* Parse and execute a source string one command line at a time, as bash does. */
int hibr_run(sh *s, const char *src)
{
	sh_runx(s, src, 0, 0);
	return s->st;
}

/* Parse the whole text without running it, reporting the first error: 0 when it parses. */
int sh_check(sh *s, const char *src)
{
	amark m = ar_mark(s->ar);
	int okeep = s->keep, more = 0, bad;
	node *n;

	n = hibr_parse(s, src, &more);
	bad = more ? sh_eoi(s, src) : !n && s->st == 2 ? 2 : 0;
	ar_rel(s->ar, m);
	s->keep = okeep;
	lg(HIBR_LDBG, "whole script checked before running: %s", bad ? "refused" : "parses");
	return bad;
}

/* Read one line of a script from a descriptor, leaving what follows it unread for the commands it runs. */
char *in_line(int fd, int seek)
{
	str b;
	char *buf, *nl;
	ssize_t n;
	char c;

	s_init(&b);
	if (seek) {
		buf = xm(HIBR_IOCH);
		while ((n = io_rdall(fd, buf, HIBR_IOCH)) > 0) {
			nl = memchr(buf, '\n', (size_t)n);
			if (nl) {
				s_add(&b, buf, (size_t)(nl - buf) + 1);
				lseek(fd, (off_t)((nl - buf) + 1 - n), SEEK_CUR);
				break;
			}
			s_add(&b, buf, (size_t)n);
		}
		free(buf);
	} else {
		while ((n = read(fd, &c, 1)) == 1 || (n < 0 && errno == EINTR)) {
			if (n != 1) {
				if (g_hup)
					break;
				continue;
			}
			s_ch(&b, c);
			if (c == '\n')
				break;
		}
	}
	if (!b.n) {
		s_free(&b);
		return 0;
	}
	return b.p;
}

/* Whether more of a script is waiting on a descriptor right now. */
int in_ready(int fd)
{
	struct pollfd p;

	p.fd = fd;
	p.events = POLLIN;
	p.revents = 0;
	return poll(&p, 1, 0) > 0;
}

/* Run a script arriving on a descriptor, each complete command as soon as it has been read; a seekable one is left just past what ran. */
int stream(sh *s, int fd)
{
	str acc;
	char *line;
	const char *rest, *c;
	unsigned base = 1;
	size_t lines = 0, tried = 0, k;
	int seek = lseek(fd, 0, SEEK_CUR) >= 0, eof = 0, done, rc;

	lg(HIBR_LDBG, "reading the script from descriptor %d %s", fd,
	   seek ? "a chunk at a time, seeking back" : "a byte at a time");
	s_init(&acc);
	while (!s->quit) {
		fflush(stdout);
		line = eof ? 0 : in_line(fd, seek);
		if (line) {
			s_cat(&acc, line);
			free(line);
			lines++;
		} else
			eof = 1;
		if (!eof && lines > HIBR_STREAMN && lines - tried < lines / 4 &&
		    in_ready(fd))
			continue;
		tried = lines;
		if (!acc.n)
			break;
		s->ln = base;
		rest = 0;
		rc = sh_runx(s, acc.p, &rest, seek);
		if (rc == 2 || s->stop)
			break;
		if (rc == 1 && eof) {
			for (lg_ln = base, c = acc.p; *c; c++)
				lg_ln += *c == '\n';
			lg(HIBR_LERR, "unexpected end of input");
			lg_ln = 0;
			s->st = 2;
			break;
		}
		done = rest ? (int)(rest - acc.p) : (int)acc.n;
		for (c = acc.p; c < acc.p + done; c++)
			base += *c == '\n';
		k = acc.n - (size_t)done;
		if (seek && k && !rc && lseek(fd, -(off_t)k, SEEK_CUR) >= 0) {
			lg(HIBR_LDBG, "gave back %lu bytes read ahead", (unsigned long)k);
			k = 0;
			eof = 0;
		}
		memmove(acc.p, acc.p + done, k + 1);
		acc.n = k;
		acc.p[k] = 0;
		for (lines = 0, c = acc.p; *c; c++)
			lines += *c == '\n';
		tried = lines;
	}
	s_free(&acc);
	return s->st;
}

/* Run the interactive read, parse and execute loop. */
int loop(sh *s)
{
	str acc;
	char *line;
	node *n;
	const char *ps;
	char *pr;
	int more = 0;

	s_init(&acc);
	while (!s->quit) {
		if (!acc.n)
			jc_poll(s, 1);
		pr = acc.n ? 0 : pr_hook(s);
		if (!pr) {
			ps = acc.n ? hibr_get(s, "PS2") : hibr_get(s, "PS1");
			if (!ps)
				ps = acc.n ? "> " : "\\u@\\h \\w\\$ ";
			pr = pr_make(s, ps);
		}
		ps = pr;
		fflush(0);
		line = ed_line(s, ps);
		free(pr);
		if (line && s->hx && strchr(line, '!')) {
			int ch = 0, bad = 0;
			size_t ln = strlen(line);
			char *ex;
			if (ln && line[ln - 1] == '\n')
				line[ln - 1] = 0;
			if (s->hist.n && !strcmp((char *)s->hist.p[s->hist.n - 1], line)) {
				free(s->hist.p[--s->hist.n]);
			}
			ex = hx_expand(s, line, &ch, &bad);
			free(line);
			if (bad) {
				free(ex);
				acc.n = 0;
				continue;
			}
			if (ch)
				fprintf(stderr, "%s\n", ex);
			hs_add(s, ex);
			line = xm(strlen(ex) + 2);
			strcpy(line, ex);
			strcat(line, "\n");
			free(ex);
		}
		if (!line && g_hup) {
			lg(HIBR_LDBG, "the terminal hung up");
			break;
		}
		if (!line) {
			if (g_int || (ferror(stdin) && errno == EINTR)) {
				g_int = 0;
				clearerr(stdin);
				acc.n = 0;
				fputc('\n', stderr);
				continue;
			}
			fputc('\n', stderr);
			break;
		}
		s_cat(&acc, line);
		free(line);
		n = hibr_parse(s, acc.p, &more);
		if (more)
			continue;
		if (n) {
			struct timespec c0, c1;
			str d;
			hs_count++;
			clock_gettime(CLOCK_MONOTONIC, &c0);
			ex(s, n);
			clock_gettime(CLOCK_MONOTONIC, &c1);
			s_init(&d);
			s_num(&d, (c1.tv_sec - c0.tv_sec) * 1000 +
					  (c1.tv_nsec - c0.tv_nsec) / 1000000);
			hibr_set(s, "DURATION", d.p, 0);
			s_free(&d);
		}
		s->stop = 0;
		ex_abline = 0;
		recycle(s);
		acc.n = 0;
		if (acc.p)
			acc.p[0] = 0;
		g_int = 0;
		if (g_hup)
			break;
	}
	s_free(&acc);
	return s->st;
}

/* Read an entire stream into a dynamic string. The stream's end of file
   is cleared before and after, because BSD libc keeps it once reached and a
   second read of stdin in one process then got nothing (json parse twice,
   macOS). */
char *slurp(FILE *f)
{
	str b;
	char *buf = xm(HIBR_IOCH);
	size_t n;

	s_init(&b);
	clearerr(f);
	while ((n = fread(buf, 1, HIBR_IOCH, f)) > 0)
		s_add(&b, buf, n);
	clearerr(f);
	free(buf);
	if (!b.p)
		s_ch(&b, 0), b.n = 0;
	return b.p;
}

/* Whether a file named as the script is one no shell should run: a folder,
   or a binary -- a NUL before the end of its first line -- said as bash
   says it, for status 126. The file is left where it started. */
int sc_refuse(FILE *f, const char *nm)
{
	struct stat st;
	char *head;
	ssize_t r;
	size_t n, k;

	if (fstat(fileno(f), &st))
		return 0;
	if (S_ISDIR(st.st_mode)) {
		lg(HIBR_LERR, "%s: %s: Is a directory", nm, nm);
		return 1;
	}
	if (!S_ISREG(st.st_mode)) {
		lg(HIBR_LDBG, "%s is not a regular file, so its head is not looked at: what is read from a pipe cannot be put back", nm);
		return 0;
	}
	head = xm(HIBR_SHEBANGN);
	r = pread(fileno(f), head, HIBR_SHEBANGN, 0);
	n = r > 0 ? (size_t)r : 0;
	for (k = 0; k < n && head[k] != '\n'; k++)
		if (!head[k]) {
			lg(HIBR_LERR, "%s: %s: cannot execute binary file", nm, nm);
			free(head);
			return 1;
		}
	free(head);
	return 0;
}

/* Keep glibc from raising its mmap threshold after a large buffer is freed:
   left dynamic, one 8 MB expansion moved every later large buffer onto the
   heap, where freeing it returns nothing, and a shell that once read a big
   file stayed 30 MB for good (Gitea #463). A fixed threshold maps anything
   over 256 kB and gives it back on free. */
void mem_tune(void)
{
#ifdef __GLIBC__
	mallopt(M_MMAP_THRESHOLD, 256 * 1024);
#endif
}

/* Release every shell resource. */
void sh_fini(sh *s)
{
	size_t i;
	var *v, *nv;

	tr_exit(s);
	pl_fini();
	tr_fini(s);
	jc_fini(s);
	ed_fini(s);
	al_fini(s);
	sc_fini(s);
	op_clear(s);
	v_free(&s->opts);
	free(s->arg0);
	m_fini(s);
	for (i = 0; i < s->held.n; i++)
		ar_free((arena *)s->held.p[i]);
	v_free(&s->held);
	for (i = 0; i < s->sbf.n; i++) {
		s_free((str *)s->sbf.p[i]);
		free(s->sbf.p[i]);
	}
	v_free(&s->sbf);
	for (i = 0; i < s->vbf.n; i++) {
		v_free((vec *)s->vbf.p[i]);
		free(s->vbf.p[i]);
	}
	v_free(&s->vbf);
	v_free(&s->fns);
	v_free(&s->fsrc);
	free(s->fht);
	for (i = 0; i < s->srcs.n; i++)
		free(s->srcs.p[i]);
	v_free(&s->srcs);
	s->src = 0;
	for (i = 0; i < s->sf.n; i++)
		free(s->sf.p[i]);
	v_free(&s->sf);
	v_free(&s->scope);
	for (i = 0; i < s->psub.n; i++)
		free(s->psub.p[i]);
	v_free(&s->psub);
	hsh_clear(s, 0);
	v_free(&s->cmds);
	ar_free(s->ar);
	ar_free(s->xa);
	for (i = 0; i < s->tsz; i++)
		for (v = s->tab[i]; v; v = nv) {
			nv = v->nx;
			v_free_el(v);
			free(v->k);
			free(v->v);
			free(v);
		}
	free(s->tab);
	if (s->avo && s->av) {
		int j;
		for (j = 0; j < s->ac; j++)
			free(s->av[j]);
		free(s->av);
	}
}

/* Ask the system which file this process is running, or return 0. */
char *sh_exe(void)
{
#ifdef __APPLE__
	uint32_t n = 0;
	char *p;

	_NSGetExecutablePath(0, &n);
	p = xm(n + 1);
	if (_NSGetExecutablePath(p, &n) == 0 && *p == '/')
		return p;
	free(p);
	return 0;
#else
	size_t n = 256;
	ssize_t r;
	char *p;

	for (;;) {
		p = xm(n);
		r = readlink("/proc/self/exe", p, n);
		if (r < 0) {
			free(p);
			return 0;
		}
		if ((size_t)r < n) {
			p[r] = 0;
			return p;
		}
		free(p);
		n *= 2;
	}
#endif
}

/* Set HIBR to this shell's own absolute path, the way bash sets BASH. */
void sh_self(sh *s, const char *a0)
{
	char *p, *cwd;
	str b;

	if ((p = sh_exe())) {
		hibr_set(s, "HIBR", p, 0);
		free(p);
		return;
	}
	lg(HIBR_LDBG, "no executable path from the system; resolving %s", a0);
	if (*a0 == '-')
		a0++;
	p = strchr(a0, '/') ? xs(a0) : findx(s, a0);
	if (!strchr(a0, '/'))
		hsh_clear(s, a0);
	if (!p) {
		lg(HIBR_LDBG, "%s not found on PATH; HIBR left unset", a0);
		return;
	}
	s_init(&b);
	if (*p != '/' && (cwd = getcwd(0, 0))) {
		s_cat(&b, cwd);
		s_ch(&b, '/');
		free(cwd);
	}
	s_cat(&b, p[0] == '.' && p[1] == '/' ? p + 2 : p);
	hibr_set(s, "HIBR", b.p, 0);
	s_free(&b);
	free(p);
}

/* PWD at startup as bash has it: the inherited one only when it names this directory, a path through a symlink kept; else the real one, exported either way. */
void sh_pwd(sh *s)
{
	const char *p = hibr_get(s, "PWD");
	struct stat a, b;
	char *cwd;

	if (p && p[0] == '/' && stat(p, &a) == 0 && stat(".", &b) == 0 &&
	    a.st_dev == b.st_dev && a.st_ino == b.st_ino)
		return;
	cwd = getcwd(0, 0);
	if (!cwd)
		return;
	lg(HIBR_LDBG, "PWD %s is not this directory; it is %s", p ? p : "(unset)", cwd);
	hibr_set(s, "PWD", cwd, 1);
	free(cwd);
}

/* Set OSTYPE, HOSTTYPE and MACHTYPE, the way bash does, from uname(). */
void sh_machine(sh *s)
{
	struct utsname u;
	str o, m;
#if !defined(__linux__)
	char *p;
#endif

	if (uname(&u) < 0) {
		lg(HIBR_LDBG, "uname failed; OSTYPE and friends left unset");
		return;
	}
	hibr_set(s, "HOSTTYPE", u.machine, 0);
	s_init(&o);
#if defined(__linux__)
	s_cat(&o, "linux-gnu");
#elif defined(__APPLE__)
	s_cat(&o, "darwin");
	for (p = u.release; *p && *p != '.'; p++)
		s_ch(&o, *p);
#else
	for (p = u.sysname; *p; p++)
		s_ch(&o, *p >= 'A' && *p <= 'Z' ? *p + 32 : *p);
#endif
	hibr_set(s, "OSTYPE", o.p, 0);
	s_init(&m);
	s_cat(&m, u.machine);
#if defined(__linux__)
	s_cat(&m, "-pc-");
#elif defined(__APPLE__)
	s_cat(&m, "-apple-");
#else
	s_ch(&m, '-');
#endif
	s_cat(&m, o.p);
	hibr_set(s, "MACHTYPE", m.p, 0);
	s_free(&m);
	s_free(&o);
}

/* Start the shell. */
int main(int ac, char **av)
{
	sh s;
	char *src = 0, *text;
	FILE *f;
	int i = 1, rc, explain = 0, plan = 0, login = 0;
	int iact = 0, dashs = 0, cmd = 0, on;
	char *p;
	const char *q;

	memset(&s, 0, sizeof s);
	lg_sh = &s;
	mem_tune();
	ex_stkinit(__builtin_frame_address(0));
	s.ar = ar_new(HIBR_ARCH);
	s.xa = ar_new(HIBR_ARCH);
	s.arg0 = xs(av[0]);
	s.pid = (long)getpid();
	pt_init(ac, av);
	v_env(&s);
	sh_pwd(&s);
	hibr_set(&s, "IFS", " \t\n", 0);
	if (!hibr_get(&s, "PS4"))
		hibr_set(&s, "PS4", "+ ", 0);
	if (!hibr_get(&s, "PATH")) {
		lg(HIBR_LDBG, "no PATH was given; the default is set, not exported, as bash's is");
		hibr_set(&s, "PATH", HIBR_DEFPATH, 0);
	}
	s.sopt |= O_PATSUB | O_AUTOFLUSH;
	tr_init(&s);
	s.t0 = (long)time(0);
	srand((unsigned)(s.t0 ^ (long)getpid()));
	hibr_set(&s, "HIBR_VERSION", HIBR_VER, 0);
	sh_self(&s, av[0]);
	sh_machine(&s);
	/* Where an administrator's catalogue installs for every user
	   (ADR 0045). Set from the compiled value unless the environment
	   already said otherwise, so a script reads one name whether or
	   not anybody overrode it -- and `m_sysdir` checks the ownership
	   of the compiled path and trusts a chosen one, which is what
	   makes one variable safe to serve both purposes. */
	if (!hibr_get(&s, "HIBR_SYSDIR"))
		hibr_set(&s, "HIBR_SYSDIR", HIBR_SYSDIR, 0);
	{
		str b;
		char *hn = xm(256);
		s_init(&b);
		s_num(&b, (long)getppid());
		hibr_set(&s, "PPID", b.p, 0);
		b.n = 0;
		s_num(&b, (long)getuid());
		hibr_set(&s, "UID", b.p, 0);
		b.n = 0;
		s_num(&b, (long)geteuid());
		hibr_set(&s, "EUID", b.p, 0);
		b.n = 0;
		s_num(&b, (long)HIBR_ABI);
		hibr_set(&s, "HIBR_ABI", b.p, 0);
		s_free(&b);
		if (!hibr_get(&s, "HOSTNAME") && gethostname(hn, 255) == 0) {
			hn[255] = 0;
			hibr_set(&s, "HOSTNAME", hn, 0);
		}
		free(hn);
	}
	if (!hibr_get(&s, "HIBR_LOGLEVEL"))
		hibr_set(&s, "HIBR_LOGLEVEL", lg_name(hibr_lv), 0);
	/* A leading dash in argv[0] is how login, getty and sshd say "this
	   is a login shell" -- the only signal they give -- so it counts the
	   same as the flag. */
	if (av[0] && av[0][0] == '-')
		login = 1;
	for (; i < ac; i++) {
		if (!strcmp(av[i], "-v") || !strcmp(av[i], "--version")) {
			printf("hibr %s abi %u\n", HIBR_VER, HIBR_ABI);
			sh_fini(&s);
			return 0;
		}
		if (!strcmp(av[i], "--login")) {
			login = 1;
			continue;
		}
		if (!strncmp(av[i], "--modules=", 10)) {
			/* Not exported: a flag is for this shell, where the
			   variable is for whatever a profile or an rc file
			   wants every shell to do. */
			hibr_set(&s, "HIBR_MODULES", av[i] + 10, 0);
			continue;
		}
		if (!strcmp(av[i], "--agent")) {
			sh_optset(&s, "agent", 1);
			continue;
		}
		if (!strcmp(av[i], "--plan")) {
			plan = 1;
			continue;
		}
		if (!strcmp(av[i], "--checkfirst")) {
			sh_optset(&s, "checkfirst", 1);
			continue;
		}
		if (!strcmp(av[i], "--explain")) {
			explain = 1;
			continue;
		}
		if (!strcmp(av[i], "-h") || !strcmp(av[i], "--help")) {
			printf("usage: hibr [-efilnuxCHS] [-d level] [-o option] [--agent]\n"
			       "            [--checkfirst] [--explain] [--plan] [--login]\n"
			       "            [--modules=off|after|before] [script [args...]]\n"
			       "       hibr -c 'commands' [name [args...]]\n"
			       "       hibr -s [args...]        # commands on standard input\n"
			       "       hibr -v | -h\n\n"
			       "  -c   run the given commands\n"
			       "  -s   read commands from standard input, the rest being\n"
			       "       the positional parameters\n"
			       "  -i   interactive: read ~/.hibrc and prompt, whether or\n"
			       "       not standard input is a terminal\n"
			       "  -n   parse only, report syntax errors, run nothing\n"
			       "  -e -f -u -x -C -H -S -o name  every option `set` takes,\n"
			       "       bundled as one word if you like (-ex), and +x to\n"
			       "       turn one off; `set -o` lists them all\n"
			       "  --agent  for a script a program runs: errors as JSON\n"
			       "       lines, set -u, strict expansion, no terminal input,\n"
			       "       HIBR_TIMEOUT seconds per foreground process\n"
			       "  --checkfirst  parse the whole script before running\n"
			       "       any of it, so a late syntax error runs nothing;\n"
			       "       otherwise each command runs as it is read, as in bash\n"
			       "  --explain  run nothing: name the mistakes the script\n"
			       "       makes, one per line; status 1 if it found any\n"
			       "  --plan  run the script's own logic but refuse every\n"
			       "       write, connection and program not known to only\n"
			       "       read, and list each one; --explain reads the text,\n"
			       "       --plan follows what it would do (given both,\n"
			       "       --explain wins)\n"
			       "  --modules  whether a module may answer a command nothing\n"
			       "       else did: off, after (the default) or before the\n"
			       "       programs on PATH; HIBR_MODULES is the same setting\n"
			       "  -l   a login shell: read /etc/profile, then the first\n"
			       "       of ~/.hibr_profile, ~/.hibr_login, ~/.profile,\n"
			       "       and ~/.hibr_logout on the way out (also when\n"
			       "       argv[0] begins with a dash, as login invokes it);\n"
			       "       --login is the same\n"
			       "  --   end of options; - the same, as in sh\n"
			       "  -d   log level: error, warning, info, debug, trace or 0-4;\n"
			       "       the same setting as $HIBR_LOGLEVEL\n"
			       "  -v --version  print version and module ABI\n"
			       "  -h --help     this\n\n"
			       "Interactive when stdin is a terminal: reads ~/.hibrc,\n"
			       "line editing, history, job control, completion.\n"
			       "Type help for the builtin list.\n");
			sh_fini(&s);
			return 0;
		}
		if (!strcmp(av[i], "--") || !strcmp(av[i], "-")) {
			i++;
			break;
		}
		if ((av[i][0] != '-' && av[i][0] != '+') || !av[i][1])
			break;
		if (av[i][1] == 'o' && !av[i][2]) {
			on = av[i][0] == '-';
			if (i + 1 >= ac) {
				sh_optlist(&s, on ? 0 : 1);
				continue;
			}
			if (sh_optset(&s, av[++i], on) != HIBR_OK) {
				sh_fini(&s);
				return 2;
			}
			continue;
		}
		/* Short options, bundled as in bash -- `hibr -lc cmd` is how
		   su and login start one -- and read by sh_optch, which `set`
		   shares, so the two spellings cannot drift apart. A letter
		   that takes a value takes the rest of its word or the next
		   one, and ends the bundle. */
		on = av[i][0] == '-';
		for (q = av[i] + 1; *q; q++) {
			if (*q == 'c' && on) {
				cmd = 1;
				continue;
			}
			if (*q == 'i') {
				iact = on;
				continue;
			}
			if (*q == 's') {
				dashs = on;
				continue;
			}
			if (*q == 'l') {
				login = on;
				continue;
			}
			if (*q == 'd' && on) {
				p = q[1] ? (char *)q + 1 :
				    i + 1 < ac ? av[++i] : 0;
				if (!p) {
					lg(HIBR_LERR, "-d: needs a level");
					sh_fini(&s);
					return 2;
				}
				if (v_setlevel(&s, p) != HIBR_OK) {
					sh_fini(&s);
					return 2;
				}
				break;
			}
			if (sh_optch(&s, *q, on) != HIBR_OK) {
				lg(HIBR_LERR, "%c%c: invalid option", av[i][0],
				   *q);
				fprintf(stderr, "usage: hibr [options] [script [args...]], hibr -h for the list\n");
				sh_fini(&s);
				return 2;
			}
		}
	}
	if (cmd) {
		lg(HIBR_LDBG, "-c takes the first word after the options, as bash's does");
		if (i >= ac) {
			lg(HIBR_LERR, "-c: needs a command");
			sh_fini(&s);
			return 2;
		}
		src = xs(av[i++]);
	}
	g_login = login;
	if (iact) {
		s.it = 1;
		if (!explain && !s.noexec) {
			sig_init();
			jc_init(&s);
		}
	}
	if (plan && !explain)
		pl_init(&s);
	/* The profile files come before anything this shell was asked to do,
	   and before the title it may be asked to wear: they are the
	   machine's own setup, which a script or a command may rely on.
	   Skipped for -n and --explain, which run nothing by contract. */
	if (login && !s.noexec && !explain)
		rc_login(&s);
	if (src) {
		s.sopt |= O_DASHC;
		if (i < ac) {
			free(s.arg0);
			s.arg0 = xs(av[i]);
			i++;
		}
		if (i < ac)
			v_pos(&s, ac - i, av + i);
		sh_proctitle(&s);
		/* -i -c reads the rc file, as bash does: the flag says this
		   is a shell somebody is talking to, whatever it was given. */
		if (iact && !explain && !s.noexec)
			rc_load(&s);
		rc = explain ? sh_explain(&s, src) :
		     (s.sopt & O_CHECK) && sh_check(&s, src) ? 2 : hibr_run(&s, src);
		free(src);
		if (login)
			rc_logout(&s);
		sh_fini(&s);
		return rc;
	}
	if (i < ac && !dashs) {
		f = fopen(av[i], "r");
		if (!f) {
			lg(HIBR_LERR, "%s: %s", av[i], strerror(errno));
			sh_fini(&s);
			return HIBR_NOCMD;
		}
		if (sc_refuse(f, av[i])) {
			fclose(f);
			sh_fini(&s);
			return HIBR_NOEXEC;
		}
		free(s.arg0);
		s.arg0 = xs(av[i]);
		s.src = sr_name(&s, av[i]);
		ex_fnmain = 1;
		if (i + 1 < ac)
			v_pos(&s, ac - i - 1, av + i + 1);
		sh_proctitle(&s);
		text = slurp(f);
		fclose(f);
		rc = explain ? sh_explain(&s, text) :
		     (s.sopt & O_CHECK) && sh_check(&s, text) ? 2 : hibr_run(&s, text);
		free(text);
		if (login)
			rc_logout(&s);
		sh_fini(&s);
		return rc;
	}
	/* Commands come from standard input now, whether -s asked for it or
	   nothing named a script -- which is what $-'s own `s` says. With -s
	   whatever is left is the positional parameters, so a name there is
	   $1 and never a file to open. */
	s.sopt |= O_DASHS;
	if (dashs && i < ac)
		v_pos(&s, ac - i, av + i);
	sh_proctitle(&s);
	if (explain) {
		text = slurp(stdin);
		rc = sh_explain(&s, text);
		free(text);
		sh_fini(&s);
		return rc;
	}
	if (iact || isatty(0)) {
		s.it = 1;
		s.hx = 1;
		if (!iact) {
			sig_init();
			jc_init(&s);
		}
		ed_init(&s);
		rc_load(&s);
		lg(HIBR_LINF, "interactive shell, pid %ld", (long)getpid());
		rc = loop(&s);
		if (g_hup)
			sh_hupnow(&s);
	} else if (s.sopt & O_CHECK) {
		text = slurp(stdin);
		rc = sh_check(&s, text) ? 2 : hibr_run(&s, text);
		free(text);
	} else {
		rc = stream(&s, 0);
	}
	if (login)
		rc_logout(&s);
	sh_fini(&s);
	return rc;
}
