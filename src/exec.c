#include "pri.h"
#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/stat.h>
#ifdef __linux__
#include <sys/syscall.h>
#endif
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

extern volatile sig_atomic_t jc_chld;

char *xnum(sh *s, long v);
char *xone(sh *s, word *w);

/* What a builtin printed goes out as it ends (autoflush, on by default, as bash writes): asked of the buffer first, so a command that printed nothing costs no call. Output that could not be written, on a full disk or a closed descriptor, is said once in nm's name and is HIBR_FAIL, as in bash; whoever trusted a 0 lost the data. */
int ex_flushout(const char *nm)
{
	int e;

#ifdef __GLIBC__
	if (stdout->_IO_write_ptr == stdout->_IO_write_base &&
	    !ferror_unlocked(stdout))
		return HIBR_OK;
#endif
	errno = 0;
	if (fflush(stdout) == 0 && !ferror(stdout))
		return HIBR_OK;
	e = errno;
	clearerr(stdout);
	if (e)
		lg(HIBR_LERR, "%s: write error: %s", nm, strerror(e));
	else
		lg(HIBR_LERR, "%s: write error", nm);
	return HIBR_FAIL;
}

/* Translate a wait status into a shell exit code. */
int wstat(int w)
{
	if (WIFEXITED(w))
		return WEXITSTATUS(w);
	if (WIFSIGNALED(w))
		return 128 + WTERMSIG(w);
	return HIBR_FAIL;
}

/* Release a heap environment vector. */
void envfree(char **e)
{
	char **p = e;

	while (p && *p)
		free(*p++);
	free(e);
}

/* The remembered path for a command name, or null when there is none. */
const char *hsh_get(sh *s, const char *nm)
{
	size_t i, n = strlen(nm);
	const char *e;

	for (i = 0; i < s->cmds.n; i++) {
		e = (const char *)s->cmds.p[i];
		if (!strncmp(e, nm, n) && e[n] == '=')
			return e + n + 1;
	}
	return 0;
}

/* Forget one remembered command, or all of them. */
void hsh_clear(sh *s, const char *nm)
{
	size_t i, n = nm ? strlen(nm) : 0;
	const char *e;

	for (i = s->cmds.n; i--;) {
		e = (const char *)s->cmds.p[i];
		if (nm && (strncmp(e, nm, n) || e[n] != '='))
			continue;
		free(s->cmds.p[i]);
		s->cmds.p[i] = s->cmds.p[--s->cmds.n];
	}
	lg(HIBR_LDBG, "forgot %s", nm ? nm : "every remembered command");
}

/* Remember where a command was found. */
void hsh_put(sh *s, const char *nm, const char *path)
{
	str b;

	hsh_clear(s, nm);
	s_init(&b);
	s_cat(&b, nm);
	s_ch(&b, '=');
	s_cat(&b, path);
	v_add(&s->cmds, b.p);
}

/* A file the kernel refused as no executable format is a script with no
   #! line, and runs in a new shell, as POSIX and bash have it -- unless its
   first line holds a NUL, which makes it a binary bash also refuses. Only
   returns when it could not. */
void ex_noshebang(sh *s, const char *path, char **av, char **env)
{
	char *head;
	char **nv;
	const char *self = hibr_get(s, "HIBR");
	ssize_t n;
	size_t ac, k;
	int fd;

	if (errno != ENOEXEC || !self || !*self)
		return;
	fd = open(path, O_RDONLY | O_CLOEXEC);
	if (fd < 0)
		return;
	head = xm(HIBR_SHEBANGN);
	n = read(fd, head, HIBR_SHEBANGN);
	close(fd);
	if (n < 0 || memchr(head, 0, (size_t)n)) {
		free(head);
		errno = ENOEXEC;
		return;
	}
	free(head);
	for (ac = 0; av[ac]; ac++)
		;
	nv = xm(sizeof *nv * (ac + 2));
	nv[0] = (char *)self;
	nv[1] = (char *)path;
	for (k = 1; k <= ac; k++)
		nv[k + 1] = av[k];
	lg(HIBR_LDBG, "%s has no #! line, so a new shell runs it", path);
	execve(self, nv, env);
	free(nv);
	errno = ENOEXEC;
}

/* Say why a command named by a path cannot run, as bash does, and give
   bash's status for it: 127 when there is nothing there, 126 otherwise. */
int ex_why(const char *nm, const char *who)
{
	struct stat sb;
	int e;

	if (stat(nm, &sb))
		e = errno;
	else if (S_ISDIR(sb.st_mode))
		e = EISDIR;
	else
		e = access(nm, X_OK) ? errno : ENOEXEC;
	if (who)
		lg(HIBR_LERR, "%s: %s: %s", who, nm, strerror(e));
	else
		lg(HIBR_LERR, "%s: %s", nm, strerror(e));
	return e == ENOENT ? HIBR_NOCMD : HIBR_NOEXEC;
}

/* The path command -p looks along in place of PATH, for the one lookup it
   makes; nothing else sees it, and the command hash is left alone. */
const char *x_pathover;

/* Locate an executable along PATH; a name with a slash is taken as it is,
   if it is a file that may be run. */
char *findx(sh *s, const char *nm)
{
	const char *p = x_pathover ? x_pathover : hibr_get(s, "PATH");
	const char *q;
	struct stat sb;
	str b;

	if (strchr(nm, '/'))
		return !access(nm, X_OK) && !stat(nm, &sb) && !S_ISDIR(sb.st_mode) ?
		       xs(nm) : 0;
	q = x_pathover ? 0 : hsh_get(s, nm);
	if (q) {
		if (access(q, X_OK) == 0)
			return xs(q);
		lg(HIBR_LDBG, "%s moved; looking again", nm);
		hsh_clear(s, nm);
	}
	if (!p) {
		lg(HIBR_LDBG, "PATH is unset, so %s is not looked for along it", nm);
		return 0;
	}
	while (*p) {
		size_t n;
		q = strchr(p, ':');
		n = q ? (size_t)(q - p) : strlen(p);
		s_init(&b);
		if (n)
			s_add(&b, p, n);
		else
			s_ch(&b, '.');
		s_ch(&b, '/');
		s_cat(&b, nm);
		if (access(b.p, X_OK) == 0) {
			if (!x_pathover)
				hsh_put(s, nm, b.p);
			return b.p;
		}
		s_free(&b);
		if (!q)
			break;
		p = q + 1;
	}
	return 0;
}

/* Find a file to source along PATH: readable and regular, not executable. */
char *findr(sh *s, const char *nm)
{
	const char *p = hibr_get(s, "PATH");
	const char *q;
	struct stat st;
	str b;

	if (!p) {
		lg(HIBR_LDBG, "PATH is unset, so %s is not looked for along it", nm);
		return 0;
	}
	while (*p) {
		size_t n;
		q = strchr(p, ':');
		n = q ? (size_t)(q - p) : strlen(p);
		s_init(&b);
		if (n)
			s_add(&b, p, n);
		else
			s_ch(&b, '.');
		s_ch(&b, '/');
		s_cat(&b, nm);
		if (stat(b.p, &st) == 0 && S_ISREG(st.st_mode) &&
		    access(b.p, R_OK) == 0) {
			lg(HIBR_LDBG, "source: %s found as %s", nm, b.p);
			return b.p;
		}
		s_free(&b);
		if (!q)
			break;
		p = q + 1;
	}
	return 0;
}

/* Give a here-document body a readable descriptor: on Linux a memfd, which is seekable, so `read` takes a line in one block and puts back what it did not use, where a pipe has to be read a byte a call (`read -ra w <<< "$text"` of 13 kB was 13,000 system calls, the desktop's hello of a pane 6-17 ms); a pipe elsewhere, and a temporary file past what a pipe holds. */
int hdfd(const char *t, size_t n)
{
	int pf[2], fd;
	const char *td;
	str nm;

#ifdef __linux__
	fd = (int)syscall(SYS_memfd_create, "hibr-here", 0);
	if (fd >= 0) {
		if ((n == 0 || write(fd, t, n) == (ssize_t)n) && lseek(fd, 0, SEEK_SET) == 0)
			return fd;
		close(fd);
	}
#endif
	if (n < HIBR_HDMAX) {
		if (pipe(pf) < 0) {
			lg(HIBR_LERR, "pipe: %s", strerror(errno));
			return -1;
		}
		fcntl(pf[1], F_SETFL, O_NONBLOCK);
		if (write(pf[1], t, n) == (ssize_t)n) {
			close(pf[1]);
			return pf[0];
		}
		lg(HIBR_LDBG, "here-document did not fit the pipe; spilling it");
		close(pf[0]);
		close(pf[1]);
	}
	td = getenv("TMPDIR");
	s_init(&nm);
	s_cat(&nm, td && *td ? td : "/tmp");
	s_cat(&nm, "/hibr-hd-XXXXXX");
	fd = mkstemp(nm.p);
	if (fd < 0) {
		lg(HIBR_LERR, "here-document: %s", strerror(errno));
		s_free(&nm);
		return -1;
	}
	unlink(nm.p);
	s_free(&nm);
	if (write(fd, t, n) != (ssize_t)n || lseek(fd, 0, SEEK_SET) < 0) {
		lg(HIBR_LERR, "here-document spill failed");
		close(fd);
		return -1;
	}
	lg(HIBR_LDBG, "here-document spilled to a temporary file (%lu bytes)",
	   (unsigned long)n);
	return fd;
}

/* Record a descriptor so a redirection can be undone: the copy goes at 10 or above and is closed on exec, as bash keeps its, since it exists only for this shell to put back -- a plain dup took the lowest number free and was inherited, so every program run inside a function or group with a redirection, and every `exec prog <file`, held the shell's copy of what the redirection had replaced (an app process started from the desktop held its terminal). */
void rd_save(vec *sv, int fd)
{
	int *e = xm(2 * sizeof *e);

	e[0] = fd;
	e[1] = fcntl(fd, F_DUPFD_CLOEXEC, 10);
	v_add(sv, e);
}

/* Is this the text of a descriptor number: digits, and nothing else? */
int rd_isfd(const char *t)
{
	if (!t || !*t)
		return 0;
	for (; *t; t++)
		if (*t < '0' || *t > '9')
			return 0;
	return 1;
}

/* The path a shell's name for a descriptor is opened by: itself, or where /dev has no such name -- a container given only null and its like -- the one under /proc/self/fd it stands for. Without it `<(...)` had no path to give, and `> /dev/stderr` made a file of that name and lost what was said. */
char *fd_path(sh *s, char *t)
{
	const char *n;
	struct stat st;
	str p;

	if (strncmp(t, "/dev/", 5))
		return t;
	n = !strcmp(t + 5, "stdin") ? "0" : !strcmp(t + 5, "stdout") ? "1" :
	    !strcmp(t + 5, "stderr") ? "2" : !strncmp(t + 5, "fd/", 3) ? t + 8 : 0;
	if (!n || !*n || n[strspn(n, "0123456789")] || lstat(t, &st) == 0 ||
	    stat("/proc/self/fd", &st) != 0)
		return t;
	s_init(&p);
	s_cat(&p, "/proc/self/fd/");
	s_cat(&p, n);
	t = ar_dup(s->xa, p.p, p.n);
	s_free(&p);
	return t;
}

/* Apply a redirection list, optionally recording the old descriptors. */
int rd_do(sh *s, redir *r, vec *sv)
{
	amark m;
	int st = HIBR_OK;
	int fd;
	char *t;

	if (!r)
		return HIBR_OK;
	m = ar_mark(s->xa);
	fflush(0);
	for (; r; r = r->nx) {
		t = xone(s, r->w);
		fd = -1;
		if ((s->sopt & O_PLAN) && r->fd == pl_fd && !r->var) {
			pl_note(s, "would redirect descriptor %d, which holds this "
				   "record; left alone", r->fd);
			continue;
		}
		if ((s->sopt & O_PLAN) && r->k != R_DUP && r->k != R_HERE &&
		    pl_redir(s, r->k, t))
			t = "/dev/null";
		if (r->k != R_DUP && r->k != R_HERE && net_is(s, t)) {
			fd = net_open(s, t);
			if (fd < 0) {
				st = HIBR_FAIL;
				break;
			}
			if (r->var) {
				str nb;
				int hi = fd >= 10 ? fd : fcntl(fd, F_DUPFD, 10);

				if (hi >= 0 && hi != fd) {
					close(fd);
					fd = hi;
				}
				s_init(&nb);
				s_num(&nb, (long)fd);
				hibr_set(s, r->var, nb.p, 0);
				s_free(&nb);
				lg(HIBR_LDBG, "socket descriptor %d in %s", fd, r->var);
				continue;
			}
			if (sv)
				rd_save(sv, r->fd);
			if (fd != r->fd) {
				dup2(fd, r->fd);
				close(fd);
			}
			continue;
		}
		if (r->k != R_DUP && r->k != R_HERE)
			t = fd_path(s, t);
		switch (r->k) {
		case R_IN:
			fd = open(t, O_RDONLY);
			break;
		case R_OUT: {
			struct stat rs;
			int guard = s->noclob && !(r->fl & RF_CLOB) &&
				    !(stat(t, &rs) == 0 && !S_ISREG(rs.st_mode));
			fd = open(t, O_WRONLY | O_CREAT | O_TRUNC |
					    (guard ? O_EXCL : 0),
				  0666);
			if (fd < 0 && guard)
				lg(HIBR_LERR, "%s: exists (noclobber)", t);
			break;
		}
		case R_APP:
			fd = open(t, O_WRONLY | O_CREAT | O_APPEND, 0666);
			break;
		case R_RW:
			fd = open(t, O_RDWR | O_CREAT, 0666);
			break;
		case R_HERE:
			if (r->fl & RF_STR) {
				str hs;
				s_init(&hs);
				s_cat(&hs, t);
				s_ch(&hs, '\n');
				fd = hdfd(hs.p, hs.n);
				s_free(&hs);
				break;
			}
			fd = hdfd(t, strlen(t));
			if (fd < 0)
				st = HIBR_FAIL;
			break;
		case R_DUP: {
			int tgt = r->fd;
			if (!strcmp(t, "-")) {
				if (r->var) {
					const char *cur = hibr_get(s, r->var);
					if (!rd_isfd(cur)) {
						lg(HIBR_LERR, "%s: not a descriptor",
						   r->var);
						st = HIBR_FAIL;
						continue;
					}
					tgt = atoi(cur);
				}
				if (tgt == 1)
					rd_shut = 1;
				if (sv)
					rd_save(sv, tgt);
				close(tgt);
				lg(HIBR_LTRC, "closed fd %d", tgt);
				continue;
			}
			if (!rd_isfd(t) && (r->fl & RF_NOFD) && r->fd == 1 && *t) {
				struct stat rs;
				int guard = s->noclob &&
					    !(stat(t, &rs) == 0 && !S_ISREG(rs.st_mode));

				lg(HIBR_LTRC, ">& %s is &> %s: no descriptor was named", t, t);
				fd = open(t, O_WRONLY | O_CREAT | O_TRUNC |
						    (guard ? O_EXCL : 0), 0666);
				if (fd < 0) {
					lg(HIBR_LERR, "%s: %s", t, guard && errno == EEXIST ?
					   "exists (noclobber)" : strerror(errno));
					st = HIBR_FAIL;
					continue;
				}
				if (sv) {
					rd_save(sv, 1);
					rd_save(sv, 2);
				}
				dup2(fd, 1);
				dup2(fd, 2);
				if (fd > 2)
					close(fd);
				continue;
			}
			if (!rd_isfd(t)) {
				lg(HIBR_LERR, "%s: ambiguous redirect",
				   *t ? t : "\"\"");
				st = HIBR_FAIL;
				continue;
			}
			fd = atoi(t);
			if (r->var) {
				str nb;
				int hi = fcntl(fd, F_DUPFD, 10);
				if (hi < 0) {
					lg(HIBR_LERR, "%d: bad file descriptor",
					   fd);
					st = HIBR_FAIL;
					continue;
				}
				s_init(&nb);
				s_num(&nb, (long)hi);
				hibr_set(s, r->var, nb.p, 0);
				s_free(&nb);
				lg(HIBR_LDBG, "descriptor %d, a copy of %d, in %s",
				   hi, fd, r->var);
				continue;
			}
			if (sv)
				rd_save(sv, tgt);
			if (dup2(fd, tgt) < 0) {
				lg(HIBR_LERR, "%d: bad file descriptor", fd);
				st = HIBR_FAIL;
			}
			continue;
		}
		}
		if (fd < 0) {
			if (st == HIBR_OK)
				lg(HIBR_LERR, "%s: %s", t, strerror(errno));
			st = HIBR_FAIL;
			break;
		}
		if (r->var) {
			str nb;
			int hi = fcntl(fd, F_DUPFD, 10);
			if (hi >= 0) {
				close(fd);
				fd = hi;
			}
			s_init(&nb);
			s_num(&nb, (long)fd);
			hibr_set(s, r->var, nb.p, 0);
			s_free(&nb);
			lg(HIBR_LDBG, "descriptor %d in %s", fd, r->var);
			continue;
		}
		if (sv)
			rd_save(sv, r->fd);
		if (fd != r->fd) {
			if (dup2(fd, r->fd) < 0) {
				lg(HIBR_LERR, "%d: %s", r->fd, strerror(errno));
				close(fd);
				st = HIBR_FAIL;
				continue;
			}
			close(fd);
		}
		if (r->fl & RF_BOTH) {
			if (sv)
				rd_save(sv, 2);
			dup2(r->fd, 2);
		}
		lg(HIBR_LTRC, "redirect fd %d -> %s", r->fd, t);
	}
	ar_rel(s->xa, m);
	return st;
}

/* Restore descriptors saved by a redirection. */
void rd_undo(vec *sv)
{
	size_t i = sv->n;
	int *e;

	if (!i && !sv->p)
		return;
	if (i) {
		ex_flushout("redirection");
		fflush(0);
	}
	while (i--) {
		e = (int *)sv->p[i];
		if (e[1] >= 0) {
			dup2(e[1], e[0]);
			close(e[1]);
		} else {
			close(e[0]);
		}
		free(e);
	}
	v_free(sv);
}

/* Index every function by name, in a table at most half full. */
void fn_hash(sh *s)
{
	size_t i, j, m, n = 64;

	while (n < s->fns.n * 2)
		n *= 2;
	if (n != s->fhsz) {
		free(s->fht);
		s->fht = xm(n * sizeof *s->fht);
		s->fhsz = n;
	}
	memset(s->fht, 0, n * sizeof *s->fht);
	m = n - 1;
	for (i = 0; i < s->fns.n; i++) {
		j = vh(((node *)s->fns.p[i])->s) & m;
		while (s->fht[j])
			j = (j + 1) & m;
		s->fht[j] = i + 1;
	}
	s->fhok = 1;
	lg(HIBR_LTRC, "indexed %zu functions in %zu slots", s->fns.n, n);
}

/* Look a function up in the index, building it first if it is stale. */
node *fn_hfind(sh *s, const char *nm)
{
	size_t i, m;
	node *f;

	if (!s->fhok)
		fn_hash(s);
	m = s->fhsz - 1;
	for (i = vh(nm) & m; s->fht[i]; i = (i + 1) & m) {
		f = (node *)s->fns.p[s->fht[i] - 1];
		if (!strcmp(f->s, nm)) {
			s->fni = s->fht[i] - 1;
			return f;
		}
	}
	return 0;
}

/* Find a shell function by name, leaving its index for fn_src. */
node *fn_find(sh *s, const char *nm)
{
	size_t i;
	node *f;

	if (s->fns.n >= HIBR_FNHASH)
		return fn_hfind(s, nm);
	for (i = 0; i < s->fns.n; i++) {
		f = (node *)s->fns.p[i];
		if (!strcmp(f->s, nm)) {
			s->fni = i;
			return f;
		}
	}
	return 0;
}

/* Keep one copy of a source file's path for the life of the shell. */
const char *sr_name(sh *s, const char *path)
{
	size_t i;

	for (i = 0; i < s->srcs.n; i++)
		if (!strcmp((char *)s->srcs.p[i], path))
			return (char *)s->srcs.p[i];
	v_add(&s->srcs, xs(path));
	return (char *)s->srcs.p[s->srcs.n - 1];
}

/* The file a function was defined in, or null when it had none. */
const char *fn_src(sh *s, node *f)
{
	size_t i;

	if (s->fni < s->fns.n && s->fns.p[s->fni] == f)
		return (const char *)s->fsrc.p[s->fni];
	for (i = 0; i < s->fns.n; i++)
		if (s->fns.p[i] == f)
			return (const char *)s->fsrc.p[i];
	return 0;
}

/* The functions readonly -f has made so, by name: kept beside the table
   rather than in it, so the ABI does not move. */
static vec fn_ros;

/* Whether readonly -f has made a function readonly. */
int fn_isro(const char *nm)
{
	size_t i;

	for (i = 0; i < fn_ros.n; i++)
		if (!strcmp((char *)fn_ros.p[i], nm))
			return 1;
	return 0;
}

/* Make a function readonly: it can be neither defined again nor unset. */
void fn_setro(const char *nm)
{
	if (!fn_isro(nm))
		v_add(&fn_ros, xs(nm));
}

/* Register or replace a shell function. */
int fn_add(sh *s, node *f)
{
	if (fn_isro(f->s)) {
		lg(HIBR_LERR, "%s: readonly function", f->s);
		return 1;
	}
	if (fn_find(s, f->s)) {
		if ((s->sfl & SF_FN) && s->fsrc.p[s->fni] == (void *)s->src) {
			lg(HIBR_LERR, "%s:%u: %s is already defined at line %u "
			   "(strict functions)", sh_where(s), f->ln, f->s,
			   ((node *)s->fns.p[s->fni])->ln);
			return 2;
		}
		s->fns.p[s->fni] = f;
		s->fsrc.p[s->fni] = (void *)s->src;
		lg(HIBR_LDBG, "redefined function %s", f->s);
		return 0;
	}
	v_add(&s->fns, f);
	v_add(&s->fsrc, (void *)s->src);
	if (s->fhok && s->fns.n * 2 <= s->fhsz) {
		size_t j = vh(f->s) & (s->fhsz - 1);
		while (s->fht[j])
			j = (j + 1) & (s->fhsz - 1);
		s->fht[j] = s->fns.n;
	} else {
		s->fhok = 0;
	}
	lg(HIBR_LDBG, "defined function %s", f->s);
	return 0;
}

/* What an error says the running code's file is. */
const char *sh_where(sh *s)
{
	return s->src ? s->src : "command line";
}

/* Which strict checks apply to the code running now: its file's, and
   strict expansion also wherever set -S is on. */
void sh_sfl(sh *s)
{
	size_t i;

	s->sfl = 0;
	for (i = 0; i < s->sf.n; i++) {
		sfe *e = (sfe *)s->sf.p[i];
		if (e->src == s->src) {
			s->sfl = e->fl;
			break;
		}
	}
	s->strict = s->strictg || (s->sfl & SF_EXP);
}

/* Whether the first n bytes of a declared type are the type name nm. */
int ty_is(const char *ty, size_t n, const char *nm)
{
	size_t i;

	for (i = 0; i < n; i++)
		if (ty[i] != nm[i])
			return 0;
	return !nm[n];
}

/* A declared type as parameter flags, decided once when the signature is
   parsed: its kind, and TY_OPT when it ends in ? and so accepts empty. */
int ty_code(const char *ty)
{
	size_t n = strlen(ty);
	int f = 0;

	if (n && ty[n - 1] == '?') {
		f = TY_OPT;
		n--;
	}
	if (ty_is(ty, n, "int"))
		return f | TY_INT;
	if (ty_is(ty, n, "num"))
		return f | TY_NUM;
	if (ty_is(ty, n, "path"))
		return f | TY_PATH;
	if (ty_is(ty, n, "arr") || ty_is(ty, n, "map"))
		return f | TY_COPY;
	if (!ty_is(ty, n, "str") && !ty_is(ty, n, "any"))
		lg(HIBR_LWRN, "unknown parameter type %s, not checked", ty);
	return f;
}

/* Check a value against parameter flags from ty_code: what fn_bind asks on
   every call, so it looks at the value and nothing else. */
int ty_fast(int f, const char *v)
{
	int k = f & TY_KIND, dot = 0;

	if (!*v)
		return (f & TY_OPT) || (k != TY_INT && k != TY_NUM && k != TY_PATH);
	if (k != TY_INT && k != TY_NUM)
		return 1;
	if (*v == '-' || *v == '+')
		v++;
	if (!*v)
		return 0;
	for (; *v; v++) {
		if (*v == '.' && !dot && k == TY_NUM) {
			dot = 1;
			continue;
		}
		if (*v < '0' || *v > '9')
			return 0;
	}
	return 1;
}

/* Check a value against a declared parameter type; a type ending in ? also
   accepts an empty value. */
int ty_ok(const char *ty, const char *v)
{
	return !ty || !*ty || ty_fast(ty_code(ty), v);
}

/* Bind declared parameters into the function's scope. */
int fn_bind(sh *s, node *f, vec *fr, int ac, char **av)
{
	node *pm;
	char *val;
	int i = 1, self;

	for (pm = f->x; pm; pm = pm->x) {
		if (pm->f & TY_REST) {
			vec *rest = vb_get(s);
			for (; i < ac; i++)
				v_add(rest, av[i]);
			if (asg_hide(s, fr, pm->s) != HIBR_OK) {
				vb_put(s, rest);
				return HIBR_FAIL;
			}
			v_arr(s, pm->s, rest);
			vb_put(s, rest);
			return HIBR_OK;
		}
		if (i < ac) {
			val = av[i++];
		} else if (pm->w) {
			val = xone(s, pm->w);
		} else {
			lg(HIBR_LERR, "%s: missing argument %s", f->s, pm->s);
			return HIBR_FAIL;
		}
		if ((pm->f & (TY_KIND | TY_OPT)) && !ty_fast(pm->f, val)) {
			lg(HIBR_LERR, "%s: %s expects %s, got '%s'", f->s, pm->s,
			   pm->tx, val);
			return HIBR_FAIL;
		}
		self = (pm->f & TY_KIND) == TY_COPY && !strcmp(val, pm->s);
		if (self) {
			lg(HIBR_LDBG, "%s: %s is passed its own name; copied before it is hidden", f->s, pm->s);
			v_copy(s, HIBR_FNSELF, val);
			val = HIBR_FNSELF;
		}
		if (asg_hide(s, fr, pm->s) != HIBR_OK) {
			if (self)
				v_del(s, HIBR_FNSELF);
			return HIBR_FAIL;
		}
		if ((pm->f & TY_KIND) == TY_COPY)
			v_copy(s, pm->s, val);
		else
			hibr_set(s, pm->s, val, 0);
		if (self)
			v_del(s, HIBR_FNSELF);
	}
	if (i < ac) {
		lg(HIBR_LERR, "%s: too many arguments (%d given)", f->s, ac - 1);
		return HIBR_FAIL;
	}
	return HIBR_OK;
}

#ifdef HIBR_CENSUS
static FILE *ce_f;
static int ce_ok;
static dev_t ce_dev;
static ino_t ce_ino;

/* The census log, $HIBR_CENSUS, opened on first use; null when not asked for.
   Asked each time whether its descriptor is still that file: a process that
   closes what it inherited (the zygote's app processes) hands the number to
   the next descriptor it makes, and the log then wrote into a socket until
   it filled (Gitea #684). The old FILE is dropped, never closed, as closing
   it would close the descriptor now someone else's. */
FILE *ce_file(void)
{
	const char *p;
	struct stat st;

	if (ce_f && (fstat(fileno(ce_f), &st) < 0 || st.st_dev != ce_dev ||
		     st.st_ino != ce_ino)) {
		ce_f = 0;
		ce_ok = 0;
	}
	if (!ce_ok) {
		ce_ok = 1;
		p = getenv("HIBR_CENSUS");
		if (p && (ce_f = fopen(p, "a"))) {
			setvbuf(ce_f, 0, _IOLBF, 0);
			if (fstat(fileno(ce_f), &st) == 0) {
				ce_dev = st.st_dev;
				ce_ino = st.st_ino;
			}
		}
	}
	return ce_f;
}

/* Append one function call to the census: name, file, arguments, bind status,
   and each argument's shape -- i an integer, e empty, s anything else. */
void ce_log(sh *s, int ac, char **av, int bnd)
{
	FILE *f = ce_file();
	int i;

	if (!f)
		return;
	fprintf(f, "%s\t%s\t%d\t%d\t", av[0], s->src ? s->src : "", ac - 1,
		bnd);
	for (i = 1; i < ac; i++)
		fputc(!*av[i] ? 'e' : ty_ok("int", av[i]) ? 'i' : 's', f);
	fputc('\n', f);
}

/* Append an expansion strict expansion would treat differently: kind, where, value. */
void ce_exp(sh *s, const char *kind, const char *t, size_t n)
{
	FILE *f = ce_file();
	size_t i;

	if (!f)
		return;
	fprintf(f, "X\t%s\t%s\t%u\t", kind, s->src ? s->src : "", s->ln);
	for (i = 0; i < n && i < 60; i++)
		fputc(t[i] == '\t' || t[i] == '\n' ? ' ' : t[i], f);
	fputc('\n', f);
}
#endif

int ex_loops, ex_srcs, ex_abline;
/* Whether `ret` ran in the function being run now, and in the one that has
   just returned -- not `return`, which shares s->ret with it. A bound call
   to a function that never said what it returns binds empty, and this is
   how the shell can tell. */
int ex_retd, ex_lastret;
/* The functions already named for that, so each is named once. */
vec ex_retwarned;
char *ex_stk0;
size_t ex_stkmax;
int ex_fnok;
long ex_fnnest;
/* PIPESTATUS, kept as numbers (ex_ps0 the first, ex_psv every one when a
   pipeline had more than one) and made a variable only when a lookup of the
   name misses (ex_psmake), since setting an array after every command is a
   cost a loop would pay for nobody. ex_pslive says the variable exists and
   is the next status's to take away. */
int ex_ps0, ex_psn, ex_pslive, ex_psmaking;
int *ex_psv;
size_t ex_pscap;

/* Take away a PIPESTATUS made for the last status, which a new one replaces. */
void ex_psdrop(sh *s)
{
	ex_pslive = 0;
	v_del(s, "PIPESTATUS");
}

/* A pipeline of one -- a command, a subshell, [[ ]] or (( )) -- sets PIPESTATUS to its status, as bash's does. */
int ex_psone(sh *s, int st)
{
	ex_ps0 = st;
	ex_psn = 1;
	if (ex_pslive)
		ex_psdrop(s);
	return st;
}

/* A pipeline's status under pipefail: its rightmost stage that failed, as bash has it, or the last stage's when none did. */
int ex_pfail(sh *s, int st)
{
	int i;

	for (i = ex_psn - 1; i >= 0; i--)
		if (ex_psv[i]) {
			lg(HIBR_LTRC, "pipefail: stage %d of %d failed with %d", i + 1, ex_psn, ex_psv[i]);
			return s->st = ex_psv[i];
		}
	return st;
}

/* Keep stage i of n's status for PIPESTATUS; stage 0 starts a new set. */
void ex_psat(sh *s, int i, int n, int v)
{
	if ((size_t)n > ex_pscap) {
		ex_pscap = (size_t)n;
		ex_psv = xr(ex_psv, ex_pscap * sizeof *ex_psv);
	}
	if (i == 0)
		ex_psone(s, v);
	ex_psv[i] = v;
	ex_psn = n;
}

/* FUNCNAME's stack: each function being run, innermost last, and "source"
   for each file sourced among them. The array is made only when a lookup
   of the name misses (ex_fnmake), as PIPESTATUS is, and taken away when
   the stack moves; ex_fnfns counts the functions, since bash's FUNCNAME is
   empty with none, and ex_fnmain says a script file is run, which bash
   names main at the bottom (Gitea #700). */
const char **ex_fnv;
size_t ex_fnn, ex_fncap;
int ex_fnfns, ex_fnlive, ex_fnmaking, ex_fnmain;

/* Take away a FUNCNAME made for the stack as it was. */
void ex_fndrop(sh *s)
{
	ex_fnlive = 0;
	v_del(s, "FUNCNAME");
}

/* Room for one more on FUNCNAME's stack. */
void ex_fngrow(void)
{
	ex_fncap = ex_fncap ? ex_fncap * 2 : 16;
	ex_fnv = xr(ex_fnv, ex_fncap * sizeof *ex_fnv);
}

/* Put "source" on FUNCNAME's stack, or a function's name: fn_call does the
   same inline, since it is on every call. */
void ex_fnpush(sh *s, const char *nm, int isfn)
{
	if (ex_fnn == ex_fncap)
		ex_fngrow();
	ex_fnv[ex_fnn++] = nm;
	ex_fnfns += isfn;
	if (ex_fnlive)
		ex_fndrop(s);
}

/* Take the top of FUNCNAME's stack off. */
void ex_fnpop(sh *s, int isfn)
{
	ex_fnn--;
	ex_fnfns -= isfn;
	if (ex_fnlive)
		ex_fndrop(s);
}

/* Make FUNCNAME, the array, from the stack, when something asks for it. */
var *ex_fnmake(sh *s)
{
	vec *el;
	size_t i;

	ex_fnmaking = 1;
	el = vb_get(s);
	for (i = ex_fnn; i-- > 0;)
		v_add(el, (void *)ex_fnv[i]);
	if (ex_fnmain)
		v_add(el, (void *)"main");
	v_arr(s, "FUNCNAME", el);
	vb_put(s, el);
	ex_fnmaking = 0;
	ex_fnlive = 1;
	return v_find(s, "FUNCNAME");
}

/* Make PIPESTATUS, the array, from the numbers kept, when something asks for it. */
var *ex_psmake(sh *s)
{
	vec *el;
	int i;

	ex_psmaking = 1;
	el = vb_get(s);
	for (i = 0; i < ex_psn; i++)
		v_add(el, xnum(s, (long)(i ? ex_psv[i] : ex_ps0)));
	v_arr(s, "PIPESTATUS", el);
	vb_put(s, el);
	ex_psmaking = 0;
	ex_pslive = 1;
	lg(HIBR_LDBG, "PIPESTATUS made from %d statuses", ex_psn);
	return v_find(s, "PIPESTATUS");
}

/* Note where the stack begins and how far it may grow before ex_deep refuses to go deeper. */
void ex_stkinit(void *base)
{
	struct rlimit rl;
	size_t lim = (size_t)8 << 20;

	ex_stk0 = base;
	if (!getrlimit(RLIMIT_STACK, &rl) && rl.rlim_cur != RLIM_INFINITY && rl.rlim_cur > (64 << 10))
		lim = (size_t)rl.rlim_cur;
	ex_stkmax = lim / 4 * 3;
	lg(HIBR_LDBG, "the stack may grow %zu kB before nesting is refused", ex_stkmax >> 10);
}

/* Whether going a level deeper is refused: past FUNCNEST, or with most of the stack used. Said, and the script ended as an arithmetic error ends it. */
int ex_deep(sh *s, const char *what, int fn)
{
	char *here = __builtin_frame_address(0);
	size_t used;
	const char *v;

	if (fn && !ex_fnok) {
		v = hibr_get(s, "FUNCNEST");
		ex_fnnest = v ? strtol(v, 0, 10) : 0;
		ex_fnok = 1;
	}
	if (fn && ex_fnnest > 0 && s->dep >= ex_fnnest) {
		lg(HIBR_LERR, "%s: maximum function nesting level exceeded (%ld)", what, ex_fnnest);
		goto deep;
	}
	if (!ex_stk0)
		return 0;
	used = ex_stk0 > here ? (size_t)(ex_stk0 - here) : (size_t)(here - ex_stk0);
	if (used < ex_stkmax)
		return 0;
	if (fn)
		lg(HIBR_LERR, "%s: nested too deeply, %d calls down: the stack would run out", what, s->dep);
	else
		lg(HIBR_LERR, "%s: nested too deeply: the stack would run out", what);
deep:
	if (!s->intry && !(s->sopt & O_KEEPGOING)) {
		if (s->it)
			s->stop = 1;
		else
			s->quit = 1;
	}
	s->st = 1;
	return 1;
}

/* Invoke a shell function with its own positional parameters; loops outside it are not its to break. */
int fn_call(sh *s, node *f, int ac, char **av)
{
	char **oav = s->av;
	int oac = s->ac, oavo = s->avo, st, bnd, oloops = ex_loops, ord;
	vec *fr;
	const char *osrc = s->src;

	char *orty = s->rty;

	if (ex_deep(s, av[0], 1))
		return 1;
	fr = vb_get(s);
	s->src = fn_src(s, f);
	if (s->sf.n && s->src != osrc)
		sh_sfl(s);
	v_add(&s->scope, fr);
	if (ex_fnn == ex_fncap)
		ex_fngrow();
	ex_fnv[ex_fnn++] = av[0];
	ex_fnfns++;
	if (ex_fnlive)
		ex_fndrop(s);
	s->av = av + 1;
	s->ac = ac - 1;
	s->avo = 0;
	s->dep++;
	ex_loops = 0;
	s->rty = f->rt;
	bnd = HIBR_OK;
	if (f->f) {
		s->decl++;
		bnd = fn_bind(s, f, fr, ac, av);
		s->decl--;
	}
#ifdef HIBR_CENSUS
	ce_log(s, ac, av, bnd);
#endif
	ord = ex_retd;
	ex_retd = 0;
	if (bnd != HIBR_OK)
		st = 2;
	else
		st = ex(s, f->r);
	ex_lastret = ex_retd;
	ex_retd = ord;
	if (s->ret) {
		s->ret = 0;
		st = s->st;
	}
	if (s->rtrap) {
		s->st = st;
		tr_return(s);
		st = s->st;
	}
	s->dep--;
	ex_loops = oloops;
	ex_fnn--;
	ex_fnfns--;
	if (ex_fnlive)
		ex_fndrop(s);
	s->scope.n--;
	asg_pop(s, fr);
	vb_put(s, fr);
	if (s->avo && s->av) {
		int i;
		for (i = 0; i < s->ac; i++)
			free(s->av[i]);
		free(s->av);
	}
	s->av = oav;
	s->ac = oac;
	s->avo = oavo;
	s->rty = orty;
	if (s->sf.n && s->src != osrc) {
		s->src = osrc;
		sh_sfl(s);
	}
	s->src = osrc;
	return st;
}

/* $(< file): the file's contents, read here with no fork, as bash does;
   0 when the substitution is anything else. */
char *xcapfile(sh *s, const char *src)
{
	const char *p = src;
	amark m;
	node *nd;
	char *path, *r = 0;
	str o;
	int fd;

	while (*p == ' ' || *p == '\t' || *p == '\n')
		p++;
	if (*p != '<' || p[1] == '<' || p[1] == '(' || p[1] == '&')
		return 0;
	m = ar_mark(s->ar);
	nd = hibr_parse(s, src, 0);
	if (!nd || nd->k != N_CMD || nd->w || nd->aw || !nd->rd ||
	    nd->rd->nx || nd->rd->k != R_IN || nd->rd->fd != 0 ||
	    nd->rd->var) {
		ar_rel(s->ar, m);
		return 0;
	}
	path = xone(s, nd->rd->w);
	ar_rel(s->ar, m);
	s->ncap++;
	fd = open(path, O_RDONLY | O_CLOEXEC);
	if (fd < 0) {
		lg(HIBR_LERR, "%s: %s", path, strerror(errno));
		s->st = 1;
		return ar_dup(s->xa, "", 0);
	}
	s_init(&o);
	hibr_rdfd(fd, &o);
	close(fd);
	while (o.n && o.p[o.n - 1] == '\n')
		o.n--;
	r = ar_dup(s->xa, o.p ? o.p : "", o.n);
	s_free(&o);
	s->st = 0;
	lg(HIBR_LDBG, "$(< %s) read without a fork", path);
	return r;
}

/* Run a substitution's text in its child: one line that is one simple command runs with its program replacing the child, as ( ) and & already do, so $(cmd) forks once rather than twice (Gitea #451); a := capture, which needs its own pipe, and anything else -- an incomplete line included, so it is reported -- runs as a script. */
int xcaprun(sh *s, const char *src)
{
	node *nd;

	if (!strchr(src, '\n')) {
		nd = hibr_parse(s, src, 0);
		if (nd && nd->k == N_CMD && nd->f != 2) {
			lg(HIBR_LDBG, "substitution of one command: exec in place");
			s->nofork = 1;
			return ex(s, nd);
		}
	}
	hibr_run(s, src);
	return s->st;
}

/* Capture the standard output of a command substitution. */
char *xcap(sh *s, const char *src)
{
	int pf[2];
	pid_t pid;
	str o;
	char *r;
	int w;

	if ((r = xcapfile(s, src)))
		return r;
	if (pipe(pf) < 0) {
		lg(HIBR_LERR, "pipe: %s", strerror(errno));
		return ar_dup(s->xa, "", 0);
	}
	fflush(0);
	pid = (pid_t)jc_fork(s);
	if (pid < 0) {
		lg(HIBR_LERR, "fork: %s", strerror(errno));
		close(pf[0]);
		close(pf[1]);
		return ar_dup(s->xa, "", 0);
	}
	if (pid == 0) {
		close(pf[0]);
		dup2(pf[1], 1);
		close(pf[1]);
		tr_child(s, 0);
		s->it = 0;
		if (!(s->sopt & O_INHERITERR)) {
			lg(HIBR_LDBG, "substitution runs without errexit");
			s->errx = 0;
		} else if (s->errx) {
			s->errx = 2;
		}
		tr_fork(s);
		w = xcaprun(s, src);
		tr_exit(s);
		fflush(0);
		_exit(w);
	}
	close(pf[1]);
	s_init(&o);
	hibr_rdfd(pf[0], &o);
	close(pf[0]);
	jc_waitt(s, pid, pid, &w, 0);
	s->st = wstat(w);
	s->ncap++;
	while (o.n && o.p[o.n - 1] == '\n')
		o.n--;
	r = ar_dup(s->xa, o.p ? o.p : "", o.n);
	s_free(&o);
	return r;
}

static vec asv_free;
static vec asg_fr;

/* A save record for k, from the records earlier calls gave back with their name buffers, so a function call does not allocate per parameter (Gitea #451). */
struct sav *asv_new(const char *k)
{
	struct sav *sv;
	size_t n = strlen(k) + 1;
	char *kb = 0;
	size_t kc = 0;

	if (asv_free.n) {
		sv = (struct sav *)asv_free.p[--asv_free.n];
		kb = sv->k;
		kc = sv->kc;
	} else {
		sv = xm(sizeof *sv);
	}
	memset(sv, 0, sizeof *sv);
	if (n > kc) {
		free(kb);
		kc = n < 32 ? 32 : n;
		kb = xm(kc);
	}
	memcpy(kb, k, n);
	sv->k = kb;
	sv->kc = kc;
	return sv;
}

/* Give a save record back, keeping at most 256 of them. */
void asv_put(struct sav *sv)
{
	free(sv->v);
	sv->v = 0;
	sv->w = 0;
	if (asv_free.n >= 256) {
		free(sv->k);
		free(sv);
		return;
	}
	v_add(&asv_free, sv);
}

/* Remember a variable's current binding so it can be restored, and answer
   the name the prefix reaches: k itself, or the variable a nameref names.
   A reference that names nothing, or names an element, is lifted out whole
   and the prefix is a plain variable of its own name while it stands, as
   in bash. sc marks a prefix on eval or source, whose binding never sticks. */
const char *asg_keep(sh *s, vec *old, const char *k, int sc)
{
	var *v = v_find(s, k), *tv;
	const char *k0 = k, *t = k;
	struct sav *sv;
	int lift = 0;

	if (v && (v->at & A_REF)) {
		tv = v_findr(s, &t);
		if (tv && (tv->at & A_REF) && !v->ro) {
			lg(HIBR_LDBG, "%s names no variable: the reference is lifted out while the prefix stands", k);
			lift = 1;
		} else {
			lg(HIBR_LDBG, "the prefix reaches %s through a reference: that is kept", t);
			k = t;
			v = tv;
		}
	}
	sv = asv_new(k);
	sv->sc = sc;
	sv->ex = v ? v->ex : 0;
	if (!lift && v && (v->am || v->map) && !v->ro) {
		lg(HIBR_LDBG, "%s is an array: lifted out while the prefix stands", k);
		lift = 1;
	}
	if (!lift && v && (v->at & (A_INT | A_LOW | A_UPP | A_TYMASK)) && !v->ro) {
		lg(HIBR_LDBG, "%s has attributes: lifted out, and the prefix is a plain variable while it stands, as in bash", k);
		lift = 1;
	}
	if (lift)
		sv->w = v_take(s, k);
	else if (v)
		sv->v = xs(v->v);
	v_add(old, sv);
	return k == k0 ? k0 : sv->k;
}

/* Whether standard output has been closed, said as the write would: only a
   shell that has run a >&- pays for the asking, since stdio's buffer would
   otherwise take the write and report nothing. */
int rd_shut;
int rd_gone(const char *who)
{
	if (!rd_shut || fcntl(1, F_GETFD) >= 0)
		return 0;
	lg(HIBR_LERR, "%s: write error: Bad file descriptor", who);
	return 1;
}

/* Whether k was declared local by the running function or any function
   that called it -- set or not yet, since local x on its own hides the
   name without creating it. */
int asg_local(sh *s, const char *k)
{
	size_t i, j;
	vec *fr;

	for (i = s->scope.n; i-- > 0;) {
		fr = (vec *)s->scope.p[i];
		for (j = 0; j < fr->n; j++)
			if (!strcmp(((struct sav *)fr->p[j])->k, k))
				return 1;
	}
	return 0;
}

/* Shadow a variable for the rest of a function: the outer one is set aside
   whole and put back when the function returns, so an array or a map a
   local hides comes back intact.  A readonly variable cannot be shadowed,
   as in bash. */
int asg_hide(sh *s, vec *old, const char *k)
{
	var *v = v_find(s, k);
	struct sav *sv;

	if (v && v->ro) {
		lg(HIBR_LERR, "%s: readonly variable", k);
		return HIBR_FAIL;
	}
	sv = asv_new(k);
	sv->w = v_take(s, k);
	v_add(old, sv);
	return HIBR_OK;
}

/* Assign an array clause, name=(...), from a command's words.  Those after
   a declaration builtin run after it, so `declare -A m=(...)` makes m a
   local map first and fills it second.  A [key]=value element is expanded
   as an assignment is, never split or globbed; the rest split as words.
   Which elements are keyed is the word's to say, and where the key ends
   is xsubend's over the marked expansion: a value that merely reads
   [k]=v, or a key holding ]=, is never taken apart again. */
void ex_arrasg(sh *s, node *f)
{
	vec *el = vb_get(s), *ks = 0;
	size_t nl = strlen(f->s);
	word *w;
	char *kv, *mk, *e;

	for (w = f->w; w; w = w->nx) {
		if (w->p && w->p->k == P_TXT && !w->p->q && w->p->n &&
		    w->p->t[0] == '[') {
			kv = xone_fq(s, w, &mk, HIBR_XONE | HIBR_XSUB);
			e = xsubend(kv + 1, mk ? mk + 1 : 0);
			if (e && e[1] == '=') {
				*e = 0;
				if (!ks)
					ks = vb_get(s);
				while (ks->n < el->n)
					v_add(ks, 0);
				v_add(el, e + 2);
				v_add(ks, kv + 1);
			} else {
				v_add(el, kv);
			}
		} else {
			xwb(s, w, el);
		}
	}
	if (nl > 1 && f->s[nl - 1] == '+') {
		const char *nm = ar_dup(s->xa, f->s, nl - 1);
		var *v = v_findr(s, &nm);
		long next;
		if (v && v->ro) {
			lg(HIBR_LERR, "%s: readonly variable", nm);
			s->st = 1;
			v_refused = 1;
			if (ks)
				vb_put(s, ks);
			vb_put(s, el);
			return;
		}
		next = v_arrnext(s, nm);
		v_arrput(s, nm, el, ks, next);
		if (!el->n && !v_find(s, nm)) {
			vec empty = { 0, 0, 0 };
			v_arr(s, nm, &empty);
		}
	} else {
		v_arrk(s, f->s, el, ks);
	}
	if (ks)
		vb_put(s, ks);
	vb_put(s, el);
}

/* The name an array clause assigns, without the + of an append. */
char *ex_arrnm(sh *s, node *d)
{
	size_t nl = strlen(d->s);

	if (nl > 1 && d->s[nl - 1] == '+')
		return ar_dup(s->xa, d->s, nl - 1);
	return d->s;
}

/* Refuse a declaration whose array would land on a readonly variable,
   before the builtin runs and could hide that by declaring it again. */
int ex_arrro(sh *s, node *n)
{
	node *d;
	var *v;

	for (d = n->x; d; d = d->x) {
		if (d->f != 4)
			continue;
		v = v_find(s, ex_arrnm(s, d));
		if (v && v->ro) {
			lg(HIBR_LERR, "%s: readonly variable", v->k);
			return HIBR_FAIL;
		}
	}
	return HIBR_OK;
}

/* Run the array clauses that wait for their declaration builtin.  One the
   builtin itself made readonly, as `declare -r a=(...)` does, is still
   given its value: that is part of declaring it. */
void ex_arrlate(sh *s, node *n)
{
	node *d;
	var *v;
	int ro;

	for (d = n->x; d; d = d->x) {
		if (d->f != 4)
			continue;
		v = v_find(s, ex_arrnm(s, d));
		ro = v && v->ro;
		if (ro)
			v->ro = 0;
		ex_arrasg(s, d);
		if (ro && (v = v_find(s, ex_arrnm(s, d))))
			v->ro = 1;
	}
}

/* Whether the variable the last asg_hide set aside was exported, so a local
   given a value in its place is exported too. */
int asg_wasex(vec *old)
{
	struct sav *sv = old->n ? (struct sav *)old->p[old->n - 1] : 0;

	return sv && sv->w && sv->w->ex;
}

/* Where the name at the start of an assignment ends; kv itself when it
   does not start with one. */
char *asg_name(char *kv)
{
	char *p = kv;
	unsigned c;

	while ((c = (unsigned char)*p) == '_' || (c | 32) - 'a' < 26 ||
	       (c - '0' < 10 && p > kv))
		p++;
	return p;
}

/* The = of an assignment whose target ends at p: p itself, or the one of
   a += there; else the first = in the word. */
char *asg_at(char *kv, char *p)
{
	if (*p == '=')
		return p;
	if (*p == '+' && p[1] == '=')
		return p + 1;
	return strchr(kv, '=');
}

/* Where an expanded assignment's name ends: the = after the name and every
   [subscript] it has, not merely the first = in the word -- a key may hold
   one, and `m["a=b"]=1` split at the first emptied the whole map. bash
   splits after the subscript too. The subscripts are found by bi_chain,
   the one scan bi_keys and ex_asg use, with mk marking what was quoted or
   expanded, so a key's own ] or ]= is the key's. */
char *asg_eq(sh *s, char *kv, const char *mk)
{
	char *p = asg_name(kv), *r;

	if (p > kv && *p == '[') {
		*p = 0;
		r = bi_chain(s, kv, p, mk, 0, 0);
		*p = '[';
		if (r)
			p = r;
	}
	return asg_at(kv, p);
}

/* Apply temporary assignments, remembering the previous values, and put in
   env what a program's environment carries for each: the name it reached,
   once, with the value written. sc as asg_keep's. */
void asg_push(sh *s, vec *asg, vec *old, vec *env, int sc)
{
	size_t i;
	int j;
	char *kv, *q, *e;
	const char *k;
	struct sav *sv;
	str b;

	for (i = 0; i < asg->n; i++) {
		kv = (char *)asg->p[i];
		q = asg_eq(s, kv, 0);
		if (!q)
			continue;
		*q = 0;
		if (strchr(kv, '[')) {
			lg(HIBR_LERR, "`%s': not a valid identifier", kv);
			*q = '=';
			continue;
		}
		k = asg_keep(s, old, kv, sc);
		if (hibr_set(s, k, q + 1, 1) != HIBR_OK) {
			sv = (struct sav *)old->p[--old->n];
			lg(HIBR_LDBG, "%s was refused, so nothing is put back", kv);
			if (sv->w)
				v_back(s, sv->w);
			asv_put(sv);
			*q = '=';
			continue;
		}
		e = kv;
		if (k != kv) {
			s_init(&b);
			s_fmt(&b, "%s=%s", k, q + 1);
			e = ar_dup(s->xa, b.p, b.n);
			s_free(&b);
		}
		j = env->n ? v_envat(env, k) : -1;
		*q = '=';
		if (j >= 0)
			env->p[j] = e;
		else
			v_add(env, e);
	}
}

/* A prefix's binding kept for good: an export or a readonly of a name a
   pending prefix holds, as bash keeps it -- but not on eval or source,
   whose bindings go with them. The innermost prefix holding the name is
   the one kept, whole. */
void asg_fix(const char *k)
{
	size_t i, j;
	vec *fr;
	struct sav *sv;
	int hit;

	for (i = asg_fr.n; i-- > 0;) {
		fr = (vec *)asg_fr.p[i];
		hit = 0;
		for (j = 0; j < fr->n; j++) {
			sv = (struct sav *)fr->p[j];
			if (strcmp(sv->k, k))
				continue;
			if (sv->sc || (sv->w && (sv->w->at & A_REF)))
				return;
			hit = 1;
		}
		if (!hit)
			continue;
		lg(HIBR_LDBG, "%s keeps its prefix's binding, as in bash", k);
		for (j = 0; j < fr->n; j++) {
			sv = (struct sav *)fr->p[j];
			if (!strcmp(sv->k, k))
				sv->fix = 1;
		}
		return;
	}
}

/* A local given no value, of a name a pending prefix holds, starts as the
   prefix's value, exported, as in bash: 1 when it did. The value is the
   variable the local has just set aside, the last one in fr. */
int asg_inherit(sh *s, vec *fr, const char *k)
{
	struct sav *sv = fr->n ? (struct sav *)fr->p[fr->n - 1] : 0, *p;
	size_t i, j;
	vec *f;

	if (!sv || !sv->w || !sv->w->v || sv->w->am || strcmp(sv->k, k))
		return 0;
	for (i = asg_fr.n; i-- > 0;) {
		f = (vec *)asg_fr.p[i];
		for (j = 0; j < f->n; j++) {
			p = (struct sav *)f->p[j];
			if (!p->sc && !strcmp(p->k, k)) {
				lg(HIBR_LDBG, "local %s starts as its prefix's value", k);
				hibr_set(s, k, sv->w->v, 1);
				return 1;
			}
		}
	}
	return 0;
}

/* An export given a name a pending prefix holds, by declare -gx, outlasts
   the prefix: the old value comes back, exported, as bash does. */
void asg_xkeep(const char *k)
{
	size_t i, j;
	vec *fr;
	struct sav *sv;
	int hit;

	for (i = asg_fr.n; i-- > 0;) {
		fr = (vec *)asg_fr.p[i];
		hit = 0;
		for (j = 0; j < fr->n; j++) {
			sv = (struct sav *)fr->p[j];
			if (!strcmp(sv->k, k)) {
				sv->xk = 1;
				hit = 1;
			}
		}
		if (hit) {
			lg(HIBR_LDBG, "%s keeps the export declare -g gave it", k);
			return;
		}
	}
}

/* Keep an array's prefix: the array comes back with the prefix's value as
   its element 0, and the export or readonly given it, as in bash. */
void asg_arrfix(sh *s, struct sav *sv)
{
	var *t = v_find(s, sv->k), *a = sv->w;
	char *k0 = "0", *val = xs(t && t->v ? t->v : "");
	unsigned ex = t ? t->ex : 0, ro = t ? t->ro : 0;

	v_back(s, a);
	v_setp(s, sv->k, &k0, 1, val);
	a->ex |= ex;
	a->ro |= ro;
	free(val);
}

/* Keep a lifted scalar's prefix, export or readonly given it: the variable
   comes back with its attributes, and takes the prefix's value through
   them, as bash does -- `declare -i I; I=1+1 export I` leaves I=2. */
void asg_scalfix(sh *s, struct sav *sv)
{
	var *t = v_find(s, sv->k), *a = sv->w;
	char *val = xs(t && t->v ? t->v : "");
	unsigned ex = t ? t->ex : 0, ro = t ? t->ro : 0;

	v_back(s, a);
	a->ro = 0;
	hibr_set(s, sv->k, val, ex);
	if ((a = v_find(s, sv->k)))
		a->ro |= ro;
	free(val);
}

/* Put back a scalar a temporary assignment replaced, and take back the
   export it gave one that had none, as bash does -- under set -a too. The
   export goes first, so the restore does not put it in the environment
   only for it to come out again. A readonly given it while the prefix
   stood, and not kept with the prefix -- declare -gr -- is the restored
   variable's, as in bash, but one given under eval or source goes with it;
   either way the restore says nothing. */
void asg_back(sh *s, struct sav *sv)
{
	var *v = v_find(s, sv->k), *r = v && v->ro ? v : 0;

	if (r) {
		lg(HIBR_LDBG, "%s was made readonly under its prefix: %s", sv->k,
		   sv->sc ? "that goes with it" : "the old value is readonly");
		r->ro = 0;
		if (sv->sc)
			r = 0;
	}
	if (v && (sv->ex || sv->xk || !v->ex || (v->at & A_REF)))
		v = 0;
	if (v) {
		lg(HIBR_LDBG, "%s was exported by its prefix alone: no longer", sv->k);
		v->ex = 0;
		unsetenv(sv->k);
	}
	if (hibr_set(s, sv->k, sv->v, sv->ex | sv->xk) == HIBR_OK && v && v->ex) {
		v->ex = 0;
		unsetenv(sv->k);
	}
	if (r)
		r->ro = 1;
}

/* Restore variables saved by a temporary assignment. */
void asg_pop(sh *s, vec *old)
{
	size_t i = old->n;
	struct sav *sv;

	while (i--) {
		sv = (struct sav *)old->p[i];
		if (sv->fix) {
			if (sv->w && (sv->w->am || sv->w->map))
				asg_arrfix(s, sv);
			else if (sv->w)
				asg_scalfix(s, sv);
		} else if (sv->w) {
			var *w = sv->w;

			v_back(s, w);
			if (sv->xk && (w = v_find(s, sv->k))) {
				w->ex = 1;
				if (w->v)
					setenv(sv->k, w->v, 1);
			}
		} else if (sv->v) {
			asg_back(s, sv);
		} else if (sv->xk) {
			lg(HIBR_LDBG, "%s had no value before its prefix: declared, exported, empty", sv->k);
			hibr_set(s, sv->k, "", 1);
		} else {
			v_del(s, sv->k);
		}
		asv_put(sv);
	}
	old->n = 0;
}

/* Run a process substitution and name the descriptor it reads or writes. */
char *xpsub(sh *s, part *p)
{
	int pf[2], fd, w;
	int *rec;
	pid_t pid;
	str nm;
	char *r;

	if (pipe(pf) < 0) {
		lg(HIBR_LERR, "pipe: %s", strerror(errno));
		return ar_dup(s->xa, "/dev/null", 9);
	}
	fflush(0);
	pid = fork();
	if (pid < 0) {
		lg(HIBR_LERR, "fork: %s", strerror(errno));
		close(pf[0]);
		close(pf[1]);
		return ar_dup(s->xa, "/dev/null", 9);
	}
	if (pid == 0) {
		if (p->op) {
			close(pf[0]);
			dup2(pf[1], 1);
			close(pf[1]);
		} else {
			close(pf[1]);
			dup2(pf[0], 0);
			close(pf[0]);
		}
		tr_child(s, 0);
		s->it = 0;
		tr_fork(s);
		hibr_run(s, p->t);
		w = s->st;
		tr_exit(s);
		fflush(0);
		_exit(w);
	}
	if (p->op) {
		close(pf[1]);
		fd = pf[0];
	} else {
		close(pf[0]);
		fd = pf[1];
	}
	w = fcntl(fd, F_DUPFD, 60);
	if (w >= 0) {
		close(fd);
		fd = w;
	}
	rec = xm(2 * sizeof *rec);
	rec[0] = fd;
	rec[1] = (int)pid;
	v_add(&s->psub, rec);
	hibr_set(s, "!", xnum(s, (long)pid), 0);
	s_init(&nm);
	s_cat(&nm, "/dev/fd/");
	s_num(&nm, fd);
	r = ar_dup(s->xa, nm.p, nm.n);
	s_free(&nm);
	r = fd_path(s, r);
	lg(HIBR_LDBG, "process substitution on %s", r);
	return r;
}

/* Close the descriptors a command's process substitutions used, and reap
   whichever of their children have actually exited.

   The descriptor is always closed here -- the command that named it is
   done with it regardless. The pid is a different matter: a WNOHANG wait
   right after the command that used it returns 0 far more often than not,
   since a process substitution's own child is usually still writing (or
   has not even execve'd yet) the moment the reader's first ordinary
   command reaches here, which for a `while read; do ...; done < <(...)`
   loop is the very first loop iteration -- microseconds after the fork.
   Discarding the record there and then, WNOHANG result or not, is what
   orphaned the pid from ever being waited on again: the child was real
   and still running, hibr had simply stopped keeping track of it, and it
   became a zombie the moment it did exit, for nothing to ever reap.
   Kept in s->psub instead until a wait actually resolves it (reaped, or
   errors -- ECHILD because something else already reaped it, say -- but
   never merely "not yet"), so the next simple command's own call to this
   same function, whether or not it has a process substitution of its
   own, gets another try. */
int wstat(int w);
pid_t xps_pid;
int xps_st;
void xpsub_done(sh *s)
{
	size_t i, j = 0;
	int *rec;
	pid_t r;
	int w;

	for (i = 0; i < s->psub.n; i++) {
		rec = (int *)s->psub.p[i];
		if (rec[0] >= 0) {
			close(rec[0]);
			rec[0] = -1;
		}
		r = waitpid((pid_t)rec[1], &w, WNOHANG);
		if (r > 0) {
			lg(HIBR_LDBG, "substitution %d ended", rec[1]);
			xps_pid = rec[1];
			xps_st = wstat(w);
			jc_left(s);
		}
		if (r != 0)
			free(rec);
		else
			s->psub.p[j++] = rec;
	}
	s->psub.n = j;
}

/* What name+=word makes of old: the sum, for a variable declared -i, as
   bash adds rather than appends; the two joined otherwise (Gitea #461). */
void asg_cat(sh *s, var *v, const char *old, const char *add, str *out)
{
	if (v && (v->at & A_INT)) {
		long a = old && *old ? ax_run(s, old) : 0;

		s_num(out, (long)((unsigned long)a + (unsigned long)ax_run(s, add)));
		return;
	}
	s_cat(out, old ? old : "");
	s_cat(out, add);
}

/* Apply a name=value assignment to the shell variable table. A target
   with subscripts is split once, by bi_chain, which finds where each ends
   and reads its key in place: that scan also says where the = is. When
   the chain read by xsubend is not followed by one, it is read again with
   each subscript ending at the next ], as bi_keys reads text. kv is the
   expansion's own copy and is not read again, so a target that was
   assigned is left cut where it was split. */
int ex_asg(sh *s, char *kv, const char *mask, int ex_flag)
{
	char *br = asg_name(kv), *q, *ke = 0, *plus = 0;
	vec *ks;
	str cat;
	var *rv;
	int ro, how;

	if (br > kv && *br == '[')
		goto sub;
	q = asg_at(kv, br);
	if (!q)
		return HIBR_OK;
	if (s->sopt & O_ALLEXP)
		ex_flag = 1;
	*q = 0;
	if (q > kv && q[-1] == '+') {
		plus = q - 1;
		*plus = 0;
	}
	{
		int rc;
		const char *tn = kv, *val = q + 1;

		if (!plus) {
			rc = v_assign(s, kv, val, ex_flag, 1);
			*q = '=';
			return rc;
		}
		if (!ex_flag && v_append(s, kv, val)) {
			*plus = '+';
			*q = '=';
			return HIBR_OK;
		}
		s_init(&cat);
		asg_cat(s, v_findr(s, &tn), hibr_get(s, kv), q + 1, &cat);
		val = cat.p ? cat.p : "";
		rc = v_assign(s, kv, val, ex_flag, 1);
		s_free(&cat);
		*plus = '+';
		*q = '=';
		return rc;
	}
sub:
	ks = vb_get(s);
	*br = 0;
	for (how = 0; how < 2; how++) {
		ke = bi_chain(s, kv, br, mask, ks, how);
		if (ke && (*ke == '=' || (*ke == '+' && ke[1] == '=')))
			break;
		if (ke) {
			bi_unkeys(br, ke);
			*br = 0;
			ks->n = 0;
		}
		ke = 0;
	}
	if (!ke) {
		*br = '[';
		lg(HIBR_LERR, "`%s': not a valid identifier", kv);
		vb_put(s, ks);
		return HIBR_FAIL;
	}
	q = *ke == '+' ? ke + 1 : ke;
	if (s->sopt & O_ALLEXP)
		ex_flag = 1;
	v_refused = 0;
	if (q != ke) {
		const char *old = v_getp(s, kv, (char **)ks->p, (int)ks->n);
		const char *tn = kv;

		s_init(&cat);
		asg_cat(s, v_findr(s, &tn), old, q + 1, &cat);
		v_setp(s, kv, (char **)ks->p, (int)ks->n, cat.p ? cat.p : "");
		s_free(&cat);
	} else {
		v_setp(s, kv, (char **)ks->p, (int)ks->n, q + 1);
	}
	vb_put(s, ks);
	{
		const char *rn = kv;

		ro = (rv = v_findr(s, &rn)) && rv->ro;
	}
	return s->stop || ro || v_refused ? HIBR_FAIL : HIBR_OK;
}

/* Print an execution trace line, after PS4 expanded as bash expands it:
   escapes, then parameters, command substitution and arithmetic, with the
   tracing off meanwhile so a $( ) in it does not trace itself. It starts
   as "+ ", as bash's does; unset or empty, there is no prefix. An argument
   that needs quoting to read back as one word is quoted, as bash does. */
void ex_trace(sh *s, char **av, int ac)
{
	const char *ps = hibr_get(s, "PS4");
	int i;

	if (ps && *ps) {
		char *p;
		int was = s->xtr;

		s->xtr = 0;
		p = pr_make(s, ps);
		s->xtr = was;
		if (p) {
			fputs(p, stderr);
			free(p);
		}
	}
	for (i = 0; i < ac; i++) {
		const char *p = av[i];
		int bare = *p != 0;

		for (; *p && bare; p++)
			bare = xqsafe((unsigned char)*p, p == av[i]);
		fputs(bare ? av[i] : xquote(s, av[i], 0), stderr);
		if (i + 1 < ac)
			fputc(' ', stderr);
	}
	fputc('\n', stderr);
}

/* Give the result slot to the target of a :=, subscripts and all.

   A plain name is bound straight from n->s, because that is every := in a
   tight loop and it must cost nothing. A subscripted target is a word, so
   the subscript is expanded first, then split by the one helper everything
   else splits with, its expansions marked (HIBR_XSUB) so a quoted key
   stays literal and a key's own ] stays the key's. */
void ex_bind(sh *s, node *n)
{
	char *w, *mk = 0, *br, *ke;
	vec *ks;

	if (n->s) {
		v_copy(s, n->s, "RET");
		return;
	}
	if (!n->bw)
		return;
	w = xone_fq(s, n->bw, &mk, HIBR_XONE | HIBR_XSUB);
	if (!w || !*w)
		return;
	if (!strchr(w, '[')) {
		v_copy(s, w, "RET");
		return;
	}
	ks = vb_get(s);
	br = bi_keys(s, w, mk, ks, &ke);
	v_copyp(s, w, (char **)ks->p, (int)ks->n, "RET");
	if (br)
		bi_unkeys(br, ke);
	lg(HIBR_LDBG, "bound the result slot to %s", w);
	vb_put(s, ks);
}

/* Empty the slot after `x := f` when f never called `ret`, as a program
   that prints nothing binds empty; what f's last command left there is
   not f's answer. A call that succeeded and had left something is named
   once, since that is a script written for the old rule, and `ret -k` is
   how a function passes on what its last command left. */
void ex_retnone(sh *s, const char *fn, int st)
{
	const char *v = hibr_get(s, "RET");
	var *r = v_find(s, "RET");
	int left = (v && *v) || (r && (r->map || r->am));
	size_t i;

	if (!left)
		return;
	v_del(s, "RET");
	hibr_set(s, "RET", "", 0);
	if (st)
		return;
	for (i = 0; i < ex_retwarned.n; i++)
		if (!strcmp(ex_retwarned.p[i], fn))
			return;
	v_add(&ex_retwarned, xs(fn));
	lg(HIBR_LERR, "%s: bound with := and gave nothing with ret, so it bound "
		      "empty; its last command left a value -- end %s with "
		      "`ret -k` to pass that on, or `ret VALUE`", fn, fn);
}

/* Execute a simple command, builtin, function or external program; exec in place only if the fork was made for this command. */
int ex_slon;
long long ex_slacc, ex_slbud, ex_slmax[2];
unsigned ex_slgen, ex_slover[2];
long long ex_slcpu[2];
pid_t ex_slpid;
str ex_slwhat[2], ex_slwhere[2];

/* Milliseconds on a clock nobody sets, the cheapest one the platform has: `slowest` needs a frame's resolution, not a nanosecond's. */
long long ex_slms(void)
{
	struct timespec t;

#ifdef CLOCK_MONOTONIC_COARSE
	clock_gettime(CLOCK_MONOTONIC_COARSE, &t);
#else
	clock_gettime(CLOCK_MONOTONIC, &t);
#endif
	return (long long)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

/* Whether a word may be written into a log: a verb -- lowercase letters and dashes, short -- never an argument that could be a secret. */
int ex_slplain(const char *w)
{
	size_t i;

	if (!w || !islower((unsigned char)*w))
		return 0;
	for (i = 0; w[i]; i++)
		if (i >= 16 || !(islower((unsigned char)w[i]) || w[i] == '-'))
			return 0;
	return 1;
}

/* One timed command ended: its own time, less the timed commands inside it, kept in each record -- since `slowest start` and since `slowest on` -- where it is the slowest yet. */
void ex_slnote(sh *s, long long t0, long long a0, int ac, char **av)
{
	long long el = ex_slms() - t0, self = el - (ex_slacc - a0);
	int i;

	ex_slacc = a0 + el;
	if (self <= 0)
		return;
	for (i = 0; i < 2; i++) {
		if (ex_slbud > 0 && self >= ex_slbud)
			ex_slover[i]++;
		if (self <= ex_slmax[i])
			continue;
		ex_slmax[i] = self;
		ex_slwhat[i].n = 0;
		s_cat(&ex_slwhat[i], ac && av[0] ? av[0] : "an assignment");
		if (ac > 1 && ex_slplain(av[1])) {
			s_ch(&ex_slwhat[i], ' ');
			s_cat(&ex_slwhat[i], av[1]);
		}
		ex_slwhere[i].n = 0;
		s_fmt(&ex_slwhere[i], "%s:%u", sh_where(s), s->ln);
	}
}

/* The processor time this thread -- the shell's own, not a module's decoder -- has had, in milliseconds: a stall that had almost none of it was the system holding the process, not its own work. */
long long ex_slcpums(void)
{
	struct timespec t;

	if (clock_gettime(CLOCK_THREAD_CPUTIME_ID, &t) != 0)
		return 0;
	return (long long)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

/* Forget one record of `slowest`: 0 is the one since `start`, 1 the one since `on`. */
void ex_slreset(int i)
{
	ex_slcpu[i] = ex_slcpums();
	ex_slpid = getpid();
	ex_slmax[i] = 0;
	ex_slover[i] = 0;
	ex_slwhat[i].n = 0;
	ex_slwhere[i].n = 0;
}

int ex_cmd(sh *s, node *n)
{
	amark m = ar_mark(s->xa);
	vec none = { 0, 0, 0 };
	vec *asg = &none;
	vec sv = { 0, 0, 0 }, old = { 0, 0, 0 };
	char **av, **env, **am = 0;
	char *path = 0;
	job *jb = 0;
	node *f = 0;
	const hibr_bi *b = 0;
	word *w;
	int ac = 0, st = 0, w2, nofork = s->nofork, abad = 0, fr = 0, sc = 0;
	int cf[2], cap = 0, slw = ex_slon;
	unsigned ncap0 = s->ncap, slg;
	long long sl0, sla;
	pid_t pid;

	s->nofork = 0;
	if (slw) {
		sl0 = ex_slms();
		sla = ex_slacc;
		slg = ex_slgen;
	}
	s->ln = n->ln;
	if (s->dtrap)
		tr_debug(s, n->tx);
	av = xargv(s, n->w, &ac, &am);
	if (n->aw && !s->xerr && !s->stop && !s->quit) {
		v_refused = 0;
		if (ac) {
			const char *c0 = av[0][0] == 'c' && ac > 1 &&
				!strcmp(av[0], "command") ? av[1] : av[0];

			sc = (c0[0] == 'e' && !strcmp(c0, "eval")) ||
			     (c0[0] == 's' && !strcmp(c0, "source")) ||
			     (c0[0] == '.' && !c0[1]);
			asg = vb_get(s);
			v_add(&asg_fr, &old);
			fr = 1;
		}
		for (w = n->aw; w && !s->xerr; w = w->nx) {
			char *mk = 0, *kv = xone_fq(s, w, &mk, HIBR_XONE | HIBR_XASG |
						    (w->p->arr ? HIBR_XSUB : 0));
			if (s->xerr)
				break;
			if (ac) {
				vec one = { 0, 0, 0 };
				v_add(&one, kv);
				s->decl++;
				asg_push(s, &one, &old, asg, sc);
				s->decl--;
				v_free(&one);
			} else if (ex_asg(s, kv, mk, 0) != HIBR_OK) {
				abad = 1;
				if (v_refused)
					break;
			}
		}
		if (!ac && !s->xerr && abad && v_refused) {
			st = s->st = HIBR_FAIL;
			if (s->sopt & O_KEEPGOING) {
				lg(HIBR_LDBG, "a refused assignment fails the command (keepgoing)");
				goto out;
			}
			if (v_refused == 2 && !s->it) {
				lg(HIBR_LDBG, "a value its declared type refuses ends the script");
				s->quit = 1;
				goto out;
			}
			if (s->errx && !s->tst && !s->intry && !s->it) {
				lg(HIBR_LDBG, "a refused assignment under errexit ends the script, as in bash");
				s->stop = 1;
				s->quit = 1;
				goto out;
			}
			lg(HIBR_LDBG, "a refused assignment abandons the rest of the line, as in bash");
			s->stop = 1;
			ex_abline = 1;
			goto out;
		}
		if (!ac && abad)
			st = s->st ? s->st : HIBR_FAIL;
	}
	if (n->x) {
		v_refused = 0;
		for (f = n->x; f; f = f->x)
			if (f->f != 4)
				ex_arrasg(s, f);
		if (!ac && !s->xerr && v_refused) {
			st = s->st = HIBR_FAIL;
			if (s->sopt & O_KEEPGOING) {
				lg(HIBR_LDBG, "a refused array assignment fails the command (keepgoing)");
				goto out;
			}
			if (v_refused == 2 && !s->it) {
				lg(HIBR_LDBG, "a value its declared type refuses ends the script");
				s->quit = 1;
				goto out;
			}
			if (s->errx && !s->tst && !s->intry && !s->it) {
				lg(HIBR_LDBG, "a refused array assignment under errexit ends the script, as in bash");
				s->stop = 1;
				s->quit = 1;
				goto out;
			}
			lg(HIBR_LDBG, "a refused array assignment abandons the rest of the line, as in bash");
			s->stop = 1;
			ex_abline = 1;
			goto out;
		}
	}
	if (s->xerr) {
		if (s->xerr == 2 && !s->intry && !(s->sopt & O_KEEPGOING)) {
			lg(HIBR_LDBG, "an arithmetic error ends %s, as in bash",
			   s->it ? "the line" : "the script");
			if (s->it)
				s->stop = 1;
			else
				s->quit = 1;
		}
		s->xerr = 0;
		st = s->st = 1;
		goto out;
	}
	if (s->stop || s->quit) {
		st = s->st ? s->st : HIBR_FAIL;
		goto out;
	}
	if (!ac) {
		if (!abad)
			st = s->ncap != ncap0 ? s->st : 0;
		if (n->rd && rd_do(s, n->rd, &sv) == HIBR_OK)
			rd_undo(&sv);
		else if (n->rd)
			st = HIBR_FAIL;
		goto out;
	}
	if (s->xtr)
		ex_trace(s, av, ac);
	if (n->f == 2) {
		hibr_set(s, "RET", "", 0);
		s->bind = 1;
	}
	{
		const char *al = al_get(s, av[0]);
		if (al && !al_busy(s, av[0])) {
			if (rd_do(s, n->rd, &sv) == HIBR_OK)
				st = al_run(s, al, ac, av, am);
			else
				st = HIBR_FAIL;
			rd_undo(&sv);
			goto out;
		}
	}
	f = fn_find(s, av[0]);
	if (f)
		s->bind = 0;
	if (!f) {
		b = m_find(s, av[0]);
		if (!b)
			b = bi_find(av[0]);
	}
	/* A module may answer where no builtin and no function did, and
	   HIBR_MODULES says from which end: `before` lets a module's own ls
	   or cat stand in front of the ones on PATH, `after` only where PATH
	   has none -- which is every command that does not exist, and is the
	   default (ADR 0040). `off` asks nothing. A plan run never autoloads:
	   a module's init may do anything, and a dry run has promised not to.
	   The findx here is the one the search below would have made, kept so
	   the common case pays no second lookup. */
	if (!f && !b) {
		int md = m_ldwhen(s);

		if (md == MD_BEFORE) {
			if (m_ldauto(s, av[0]) == HIBR_OK)
				b = m_find(s, av[0]);
		} else if (md == MD_AFTER) {
			path = findx(s, av[0]);
			if (!path && m_ldauto(s, av[0]) == HIBR_OK)
				b = m_find(s, av[0]);
		}
	}
	if (b && ac == 1 && !strcmp(av[0], "exec")) {
		st = rd_do(s, n->rd, 0);
		lg(HIBR_LDBG, "exec: redirections made permanent");
		goto out;
	}
	if (f || b) {
		if (rd_do(s, n->rd, &sv) == HIBR_OK) {
			if (f) {
				st = fn_call(s, f, ac, av);
				if (n->f == 2 && !ex_lastret)
					ex_retnone(s, av[0], st);
			} else {
				char **oam = s->amask;
				s->amask = am;
				int dcl = (s->sfl & SF_VAR) && (bi_argk(av[0]) & 2);
				st = ex_arrro(s, n);
				s->decl += dcl;
				if (st == HIBR_OK)
					st = b->fn(s, ac, av);
				if (((s->sopt & O_AUTOFLUSH) || sv.n) &&
				    ex_flushout(av[0]) != HIBR_OK &&
				    st == HIBR_OK)
					st = HIBR_FAIL;
				s->decl -= dcl;
				s->amask = oam;
				if (st == HIBR_OK)
					ex_arrlate(s, n);
			}
		} else
			st = HIBR_FAIL;
		rd_undo(&sv);
		goto out;
	}
	if (!path)
		path = findx(s, av[0]);
	if (!path && strchr(av[0], '/')) {
		st = HIBR_FAIL;
		if (!n->rd || rd_do(s, n->rd, &sv) == HIBR_OK)
			st = ex_why(av[0], 0);
		rd_undo(&sv);
		goto out;
	}
	if (!path) {
		node *cnf = fn_find(s, "command_not_found");
		if (cnf) {
			/* fn_call shifts its own av by one (a function's $1 is
			   its first argument, not its own name), so the missing
			   command itself needs a dummy slot ahead of it to land
			   on $1 -- without this, the handler's "$@" silently
			   drops the very name it exists to be told. */
			char **nav = xm((size_t)(ac + 1) * sizeof *nav);
			int i;
			nav[0] = "command_not_found";
			for (i = 0; i < ac; i++)
				nav[i + 1] = av[i];
			st = fn_call(s, cnf, ac + 1, nav);
			free(nav);
			goto out;
		}
		if (!n->rd || rd_do(s, n->rd, &sv) == HIBR_OK)
			lg(HIBR_LERR, "%s: command not found", av[0]);
		rd_undo(&sv);
		st = HIBR_NOCMD;
		goto out;
	}
	if ((s->sopt & O_PLAN) && !pl_prog(s, &av, path)) {
		if (n->rd) {
			rd_do(s, n->rd, &sv);
			rd_undo(&sv);
		}
		free(path);
		st = HIBR_FAIL;
		goto out;
	}
	env = v_envp(s, asg);
	fflush(0);
	if (nofork) {
		if (rd_do(s, n->rd, 0) != HIBR_OK)
			_exit(HIBR_FAIL);
		execve(path, av, env);
		ex_noshebang(s, path, av, env);
		lg(HIBR_LERR, "%s: %s", path, strerror(errno));
		_exit(errno == ENOENT ? HIBR_NOCMD : HIBR_NOEXEC);
	}
	/* x := prog takes what the program writes, the way $( ) does: there is
	   no result slot in a child to fill, so the slot is filled here from a
	   pipe. Only for a plain foreground command -- a pipeline stage and a
	   background job are already running in a child whose binding dies
	   with it, which `nofork` is how this tells. A captured command is not
	   made a job either: a job hands the terminal to its child, and a
	   child whose standard output is a pipe has no use for it. */
	cap = n->f == 2 && !nofork;
	if (cap && pipe(cf) < 0) {
		lg(HIBR_LERR, "pipe: %s", strerror(errno));
		cap = 0;
	}
	if (s->it && s->tty && !cap)
		jb = jc_new(s, n->tx, 0);
	pid = (pid_t)jc_fork(s);
	if (pid < 0) {
		lg(HIBR_LERR, "fork: %s", strerror(errno));
		if (cap) {
			close(cf[0]);
			close(cf[1]);
		}
		free(path);
		envfree(env);
		st = HIBR_FAIL;
		goto out;
	}
	if (pid == 0) {
		/* Before rd_do, so a redirection the command carries of its own
		   wins over the capture, as it does for $( ). */
		if (cap) {
			close(cf[0]);
			dup2(cf[1], 1);
			close(cf[1]);
			s->it = 0;
		}
		if (jb) {
			setpgid(0, 0);
			tcsetpgrp(s->tty, getpid());
		}
		tr_child(s, jb != 0);
		if (rd_do(s, n->rd, 0) != HIBR_OK)
			_exit(HIBR_FAIL);
		execve(path, av, env);
		ex_noshebang(s, path, av, env);
		lg(HIBR_LERR, "%s: %s", path, strerror(errno));
		_exit(errno == ENOENT ? HIBR_NOCMD : HIBR_NOEXEC);
	}
	free(path);
	envfree(env);
	/* Read to the end before waiting: a program with more to say than a
	   pipe will hold would block on the write while this blocked on the
	   wait. Trailing newlines go, every one of them, which is what $( )
	   does -- the two forms have to agree on that or nothing will think to
	   check it. */
	if (cap) {
		str o;
		close(cf[1]);
		s_init(&o);
		hibr_rdfd(cf[0], &o);
		close(cf[0]);
		while (o.n && o.p[o.n - 1] == '\n')
			o.n--;
		if (o.p)
			o.p[o.n] = 0;
		hibr_set(s, "RET", o.p ? o.p : "", 0);
		lg(HIBR_LDBG, "the result slot took %zu bytes from %s", o.n,
		   av[0]);
		s_free(&o);
	}
	if (jb) {
		setpgid(pid, pid);
		jc_pid(s, jb, (long)pid);
		st = jc_fg(s, jb);
	} else {
		jc_waitt(s, pid, pid, &w2, 0);
		st = wstat(w2);
	}
out:
	/* A child has gone and this script has background jobs: reap them
	   here, where it is safe to, rather than waiting for the next one to
	   be started -- which until 0.99.91 was the only thing that did it, so
	   a burst of three jobs left three zombies until the next burst and a
	   desktop collected one an hour (Gitea #123). The flag is cleared
	   before the wait, not after, or a child that exits during it is not
	   noticed until the one after. Nothing is asked of the kernel unless a
	   child really has exited and this script really has jobs, so a loop
	   that has neither pays one load of a flag. */
	if (jc_chld && s->jobs.n && !tr_inchld) {
		jc_chld = 0;
		jc_poll(s, 0);
	}
	if (n->f == 2) {
		ex_bind(s, n);
		s->bind = 0;
	}
	if (s->srefuse) {
		s->srefuse = 0;
		st = 1;
	}
	if (fr)
		asg_fr.n--;
	if (old.n || old.p) {
		asg_pop(s, &old);
		v_free(&old);
	}
	if (asg != &none)
		vb_put(s, asg);
	if (slw && ex_slon && !f && slg == ex_slgen)
		ex_slnote(s, sl0, sla, ac, av);
	if (s->psub.n)
		xpsub_done(s);
	ar_rel(s->xa, m);
	ex_ps0 = st;
	ex_psn = 1;
	if (ex_pslive)
		ex_psdrop(s);
	s->st = st;
	return st;
}

/* Stop the shell, or the current input unit, when errexit is armed. A
   child forked for a pipeline stage, a ( ), a background job or an
   inheriting $( ) has errx 2: it stops the same way and says nothing,
   because the shell that started it sees its status -- at once, or at
   `wait` -- and says it once. Each used to print the line again. */
int ex_chk(sh *s, int st, int tested)
{
	if (st && !tested && !s->stop)
		tr_err(s, st);
	if (!st || !s->errx || tested || s->stop || s->intry || s->quit ||
	    s->ret)
		return st;
	if (s->errx == 1)
		lg(HIBR_LERR, "errexit: command failed with status %d", st);
	s->stop = 1;
	s->st = st;
	if (!s->it)
		s->quit = 1;
	return st;
}

/* Flatten a pipeline into its ordered stages. */
void pflat(node *n, vec *v)
{
	if (n->k == N_PIPE) {
		pflat(n->l, v);
		pflat(n->r, v);
		return;
	}
	v_add(v, n);
}

/* Execute a pipeline, one process per stage. t is whether the pipeline's status is being tested, which each stage
   inherits: a stage keeps errexit, as bash's does (Gitea #270), and is
   exempt from it exactly when the pipeline is. */
int ex_pipe(sh *s, node *n, int t)
{
	vec st = { 0, 0, 0 }, pids = { 0, 0, 0 };
	int in = -1, pf[2], w, rc = 0;
	size_t i;
	pid_t pid;
	job *jb = 0;
	node *q;

	pflat(n, &st);
	if (s->it && s->tty)
		jb = jc_new(s, n->tx, 0);
	for (i = 0; i < st.n; i++) {
		fflush(0);
		if (i + 1 < st.n && pipe(pf) < 0) {
			lg(HIBR_LERR, "pipe: %s", strerror(errno));
			break;
		}
		pid = (pid_t)jc_fork(s);
		if (pid < 0) {
			lg(HIBR_LERR, "fork: %s", strerror(errno));
			break;
		}
		if (pid == 0) {
			q = (node *)st.p[i];
			if (jb) {
				setpgid(0, (pid_t)jb->pgid);
				if (!jb->pgid)
					tcsetpgrp(s->tty, getpid());
			}
			if (in >= 0) {
				dup2(in, 0);
				close(in);
			}
			if (i + 1 < st.n) {
				close(pf[0]);
				dup2(pf[1], 1);
				close(pf[1]);
			}
			tr_child(s, jb != 0);
			s->it = 0;
			if (s->errx)
				s->errx = 2;
			tr_fork(s);
			if (q->k == N_CMD)
				s->nofork = 1;
			else
				tr_nojobs(s);
			s->tst = t;
			rc = ex(s, q);
			tr_exit(s);
			fflush(0);
			_exit(rc);
		}
		if (in >= 0)
			close(in);
		if (i + 1 < st.n) {
			close(pf[1]);
			in = pf[0];
		}
		if (jb) {
			setpgid(pid, (pid_t)(jb->pgid ? jb->pgid : (long)pid));
			jc_pid(s, jb, (long)pid);
		}
		v_add(&pids, (void *)(long)pid);
	}
	if (in >= 0)
		close(in);
	if (jb) {
		rc = jc_fg(s, jb);
		for (i = 0; i < pids.n; i++) {
			size_t k;
			int v = rc;

			for (k = 0; k + 1 < jc_fgst.n; k += 2)
				if (jc_fgst.p[k] == pids.p[i])
					v = (int)(long)jc_fgst.p[k + 1];
			ex_psat(s, (int)i, (int)pids.n, v);
		}
		v_free(&pids);
		v_free(&st);
		return s->st = rc;
	}
	s->pfs = 0;
	jc_tmo = 0;
	for (i = 0; i < pids.n; i++) {
		jc_waitt(s, (pid_t)(long)pids.p[i], (pid_t)(long)pids.p[i], &w, 0);
		rc = wstat(w);
		if (rc && !s->pfs)
			s->pfs = rc;
		ex_psat(s, (int)i, (int)pids.n, rc);
	}
	if (jc_tmo)
		rc = s->pfs = 124;
	v_free(&pids);
	v_free(&st);
	s->st = rc;
	return rc;
}

/* Run a command in the background. */
int ex_bg(sh *s, node *n)
{
	node *body;
	pid_t pid;
	int w, bgjc;
	job *jb;

	if (s->jobs.n)
		jc_tidy(s);
	jb = jc_new(s, n->tx, 1);
	fflush(0);
	pid = fork();

	if (pid < 0) {
		lg(HIBR_LERR, "fork: %s", strerror(errno));
		jc_drop(s, jb);
		return s->st = HIBR_FAIL;
	}
	if (pid == 0) {
		bgjc = s->it && s->tty;
		if (bgjc) {
			setpgid(0, 0);
			tr_child(s, 1);
		}
		s->it = 0;
		if (s->errx)
			s->errx = 2;
		tr_fork(s);
		tr_nojobs(s);
		if (!bgjc)
			tr_bgign(s);
		body = n->l;
		if (body && body->k == N_SUB) {
			lg(HIBR_LDBG, "( ) & runs its body in the background child, so $! is the subshell");
			ex_loops = 0;
			if (rd_do(s, body->rd, 0) != HIBR_OK)
				_exit(HIBR_FAIL);
			body = body->l;
		}
		if (body && body->k == N_CMD)
			s->nofork = 1;
		w = ex(s, body);
		tr_exit(s);
		fflush(0);
		_exit(w);
	}
	if (jb->grp)
		setpgid(pid, pid);
	else
		lg(HIBR_LDBG, "background pid %ld stays in the shell's process group", (long)pid);
	jc_pid(s, jb, (long)pid);
	hibr_set(s, "!", xnum(s, (long)pid), 0);
	if (s->it)
		jc_bgnote(s, jb);
	lg(HIBR_LINF, "background pid %ld", (long)pid);
	return s->st = 0;
}

/* Run a command list inside a subshell process. t is whether the subshell's status is being tested: what runs inside is
   exempt from errexit exactly when a { } group there would be. */
int ex_sub(sh *s, node *n, int t)
{
	pid_t pid;
	int w;

	fflush(0);
	pid = (pid_t)jc_fork(s);

	if (pid < 0) {
		lg(HIBR_LERR, "fork: %s", strerror(errno));
		return s->st = HIBR_FAIL;
	}
	if (pid == 0) {
		tr_child(s, 0);
		s->it = 0;
		if (s->errx)
			s->errx = 2;
		tr_fork(s);
		tr_nojobs(s);
		ex_loops = 0;
		if (rd_do(s, n->rd, 0) != HIBR_OK)
			_exit(HIBR_FAIL);
		s->tst = t;
		if (n->l && n->l->k == N_CMD && n->l->f != 2) {
			lg(HIBR_LDBG, "( ) of one command: its program replaces the subshell (Gitea #451)");
			s->nofork = 1;
		}
		w = ex(s, n->l);
		tr_exit(s);
		fflush(0);
		_exit(w);
	}
	jc_waitt(s, pid, pid, &w, 0);
	return s->st = wstat(w);
}

/* Execute a while or until loop. */
int ex_loop(sh *s, node *n, int t)
{
	int st = 0, c;

	for (;;) {
		if (s->quit || s->stop || s->ret)
			break;
		s->tst = 1;
		c = ex(s, n->l);
		s->tst = 0;
		if (s->quit || s->stop || s->ret) {
			st = c;
			break;
		}
		if (n->k == N_UNTIL ? c == 0 : c != 0)
			break;
		s->tst = t;
		st = ex(s, n->r);
		if (s->brk) {
			s->brk--;
			break;
		}
		if (s->cont) {
			s->cont--;
			if (s->cont)
				break;
		}
		if (s->quit || s->stop || s->ret)
			break;
	}
	return s->st = st;
}

/* Execute a for loop over a word list or the positional parameters. */
int ex_for(sh *s, node *n, int t)
{
	amark m = ar_mark(s->xa);
	vec o = { 0, 0, 0 };
	word *w;
	size_t i;
	int st = 0;

	if (n->f)
		for (w = n->w; w; w = w->nx)
			xwb(s, w, &o);
	else
		for (i = 0; i < (size_t)s->ac; i++)
			v_add(&o, s->av[i]);
	for (i = 0; i < o.n; i++) {
		if (v_assign(s, n->s, (char *)o.p[i], 0, 1) != HIBR_OK) {
			s->srefuse = 0;
			st = 1;
			break;
		}
		s->tst = t;
		st = ex(s, n->r);
		if (s->brk) {
			s->brk--;
			break;
		}
		if (s->cont) {
			s->cont--;
			if (s->cont)
				break;
		}
		if (s->quit || s->stop || s->ret)
			break;
	}
	v_free(&o);
	ar_rel(s->xa, m);
	return s->st = st;
}

/* Execute a case statement. */
int ex_case(sh *s, node *n, int t)
{
	amark m = ar_mark(s->xa);
	char *sub = xone(s, n->w);
	node *cl;
	word *w;
	int st = 0, hit = 0;

	for (cl = n->l; cl; cl = cl->x) {
		if (!hit) {
			for (w = cl->w; w; w = w->nx)
				if (gmatch(xpat(s, w), sub)) {
					hit = 1;
					break;
				}
			if (!hit)
				continue;
		}
		lg(HIBR_LTRC, "case: clause matched %s", sub);
		s->tst = t;
		st = ex(s, cl->r);
		if (cl->f == 1)
			continue;
		if (cl->f == 2) {
			hit = 0;
			continue;
		}
		break;
	}
	ar_rel(s->xa, m);
	return s->st = st;
}

/* Execute a C-style for loop. */
int ex_cfor(sh *s, node *n, int t)
{
	word *wi = n->w, *wc = wi ? wi->nx : 0, *wstep = wc ? wc->nx : 0;
	int st = 0;

	if (wi && wi->p->n)
		ax_text(s, wi->p);
	for (;;) {
		if (s->quit || s->stop || s->ret)
			break;
		if (wc && wc->p->n && wc->p->t[strspn(wc->p->t, " \t\n")]) {
			int go = ax_text(s, wc->p);

			if (s->xerr) {
				s->xerr = 0;
				st = HIBR_FAIL;
				break;
			}
			if (!go)
				break;
		}
		s->tst = t;
		st = ex(s, n->r);
		if (s->brk) {
			s->brk--;
			break;
		}
		if (s->cont) {
			s->cont--;
			if (s->cont)
				break;
		}
		if (s->quit || s->stop || s->ret)
			break;
		if (wstep && wstep->p->n)
			ax_text(s, wstep->p);
	}
	return s->st = st;
}

struct cx { sh *s; word **it; size_t n, i; int bad, skip, depth; };

int cx_or(struct cx *c);

/* The operator text of a [[ ]] item, or NULL for an operand. */
const char *cx_op(struct cx *c, size_t i)
{
	if (i >= c->n)
		return 0;
	return c->it[i]->p && c->it[i]->p->op == -1 ? c->it[i]->p->t : 0;
}

/* True if the item at i is the literal word given. */
int cx_is(struct cx *c, size_t i, const char *t)
{
	const char *l;

	if (i >= c->n)
		return 0;
	if (cx_op(c, i))
		return !strcmp(cx_op(c, i), t);
	l = w_lit(c->it[i]);
	return l && !strcmp(l, t);
}

/* An operand of a numeric [[ ]] comparison, which bash evaluates as an
   arithmetic expression: blank is 0, and an error sets *no, making the
   comparison false with status 1 and the script going on, as bash's does. */
long cx_num(struct cx *c, const char *a, int *no)
{
	const char *p = a;
	long v;

	if (c->s->xerr) {
		*no = 1;
		return 0;
	}
	while (*p == ' ' || *p == '\t' || *p == '\n')
		p++;
	if (!*p)
		return 0;
	v = ax_run(c->s, a);
	if (c->s->xerr) {
		lg(HIBR_LDBG, "[[: %s is not an expression; the test is false", a);
		c->s->xerr = 0;
		*no = 1;
	}
	return v;
}

/* The right side of =~ as a regular expression: what was quoted matches
   itself, so its metacharacters are escaped, and the rest is the regex,
   as in bash. A word that was all literal text is the regex as written. */
char *cx_rx(struct cx *c, size_t i)
{
	word *w = c->it[i];
	char *v, *m;
	str o;
	size_t k, n;
	int st;

	if (c->skip)
		return (char *)"";
	if (w->p && w->p->op == -2)
		return w->p->t;
	st = c->s->strict;
	c->s->strict = 0;
	v = xone_q(c->s, w, &m);
	c->s->strict = st;
	if (!m)
		return v;
	n = strlen(v);
	s_init(&o);
	for (k = 0; k < n; k++) {
		if (!m[k] && v[k] == '[') {
			size_t e = k + 1;

			if (e < n && v[e] == '^')
				e++;
			if (e < n && v[e] == ']')
				e++;
			while (e < n && v[e] != ']') {
				if (v[e] == '[' && e + 1 < n && strchr(":.=", v[e + 1])) {
					const char *z = strstr(v + e + 2, v[e + 1] == ':' ? ":]" :
							       v[e + 1] == '.' ? ".]" : "=]");
					if (z) {
						e = (size_t)(z - v) + 2;
						continue;
					}
				}
				e++;
			}
			if (e < n) {
				s_add(&o, v + k, e - k + 1);
				k = e;
				continue;
			}
		}
		if (m[k] && strchr("\\^$.|?*+()[]{}", v[k]))
			s_ch(&o, '\\');
		s_ch(&o, v[k]);
	}
	v = ar_dup(c->s->xa, o.p ? o.p : "", o.n);
	s_free(&o);
	return v;
}

/* Expand an operand, unless this branch is being skipped. */
char *cx_val(struct cx *c, size_t i)
{
	word *w = c->it[i];

	if (c->skip)
		return (char *)"";
	if (w->p && w->p->op == -2)
		return w->p->t;
	return xone(c->s, w);
}

/* Order two modification times to the nanosecond, as bash does: -1, 0, 1. */
int cx_mtcmp(struct stat *x, struct stat *y)
{
	if (x->st_mtime != y->st_mtime)
		return x->st_mtime < y->st_mtime ? -1 : 1;
	if (HIBR_MTNS(*x) != HIBR_MTNS(*y))
		return HIBR_MTNS(*x) < HIBR_MTNS(*y) ? -1 : 1;
	return 0;
}

/* Compare modification times or identity of two paths. */
int cx_files(const char *a, const char *op, const char *b)
{
	struct stat x, y;
	int hx = stat(a, &x) == 0, hy = stat(b, &y) == 0;

	if (!strcmp(op, "-nt"))
		return hx && (!hy || cx_mtcmp(&x, &y) > 0);
	if (!strcmp(op, "-ot"))
		return hy && (!hx || cx_mtcmp(&x, &y) < 0);
	return hx && hy && x.st_dev == y.st_dev && x.st_ino == y.st_ino;
}

/* Copy what =~ put in M into BASH_REMATCH too, so a script written for bash finds its captures there. */
void cx_rematch(sh *s, const char *from)
{
	size_t i, n = v_alen(s, from);
	const char *v;
	var *br = v_find(s, "BASH_REMATCH");

	if (br && br->ro)
		return;
	v_del(s, "BASH_REMATCH");
	for (i = 0; i < n; i++) {
		v = v_getel(s, from, (long)i);
		v_setel(s, "BASH_REMATCH", (long)i, v ? v : "");
	}
}

/* Evaluate a primary: group, unary test, binary test or bare string. */
int cx_prim(struct cx *c)
{
	static const char *const bin[] = { "==", "=", "!=", "=~", "<", ">", "-eq", "-ne",
			      "-lt", "-le", "-gt", "-ge", "-nt", "-ot", "-ef", 0 };
	char *a, *b, *op;
	int k, r;

	if (c->i >= c->n) {
		c->bad = 1;
		return 0;
	}
	if (cx_is(c, c->i, "(") && cx_op(c, c->i)) {
		if (++c->depth > HIBR_DEPTH) {
			if (!c->bad)
				lg(HIBR_LERR, "[[: nested more than %d deep", HIBR_DEPTH);
			c->bad = 1;
			c->i = c->n;
			return 0;
		}
		c->i++;
		r = cx_or(c);
		c->depth--;
		if (!cx_is(c, c->i, ")")) {
			if (!c->bad)
				lg(HIBR_LERR, "[[: expected )");
			c->bad = 1;
			return 0;
		}
		c->i++;
		return r;
	}
	k = 0;
	if (c->i + 2 < c->n)
		while (bin[k] && !cx_is(c, c->i + 1, bin[k]))
			k++;
	else
		while (bin[k])
			k++;
	if (bin[k]) {
		a = cx_val(c, c->i);
		op = (char *)bin[k];
		c->i += 2;
		if (!strcmp(op, "==") || !strcmp(op, "=") || !strcmp(op, "!=")) {
			b = c->skip ? (char *)"" : xpat(c->s, c->it[c->i]);
			c->i++;
			r = gmatch(b, a);
			return op[0] == '!' ? !r : r;
		}
		b = !strcmp(op, "=~") ? cx_rx(c, c->i) : cx_val(c, c->i);
		c->i++;
		if (c->skip)
			return 0;
		if (!strcmp(op, "=~")) {
			char *mv[4];
			var *mr = v_find(c->s, "M");
			int ro = mr && mr->ro;

			if (ro)
				lg(HIBR_LDBG, "=~: M is readonly, so only BASH_REMATCH is filled");
			mv[0] = "match";
			mv[1] = a;
			mv[2] = b;
			mv[3] = ro ? HIBR_RXTMP : "M";
			r = b_match(c->s, 4, mv);
			if (r == 2)
				c->bad = 1;
			cx_rematch(c->s, mv[3]);
			if (ro)
				v_del(c->s, HIBR_RXTMP);
			return r == HIBR_OK;
		}
		if (!strcmp(op, "<"))
			return strcmp(a, b) < 0;
		if (!strcmp(op, ">"))
			return strcmp(a, b) > 0;
		if (op[0] == '-' && (op[1] == 'n' || op[1] == 'o' || op[1] == 'e') &&
		    (op[2] == 't' || op[2] == 'f'))
			return cx_files(a, op, b);
		if (t_cmp(0, op, 0) >= 0) {
			int no = 0;
			long x = cx_num(c, a, &no), y = no ? 0 : cx_num(c, b, &no);

			return no ? 0 : t_cmp(x, op, y);
		}
		r = t_two(a, op, b);
		return r > 0;
	}
	if (c->i + 1 < c->n && !cx_op(c, c->i) && w_lit(c->it[c->i]) &&
	    w_lit(c->it[c->i])[0] == '-' && w_lit(c->it[c->i])[1] &&
	    !w_lit(c->it[c->i])[2] && !cx_op(c, c->i + 1)) {
		op = w_lit(c->it[c->i]);
		c->i++;
		a = cx_val(c, c->i);
		c->i++;
		if (c->skip)
			return 0;
		if (op[1] == 'v') {
			word *aw = c->it[c->i - 1];
			char *mk = 0, *nm;
			nm = aw->p && aw->p->op == -2 ? a :
						       xone_fq(c->s, aw, &mk, HIBR_XONE | HIBR_XSUB);
			return t_isset(c->s, nm, mk);
		}
		r = t_one(op, a);
		if (r < 0) {
			lg(HIBR_LERR, "[[: %s: unknown test", op);
			c->bad = 1;
			return 0;
		}
		return r;
	}
	a = cx_val(c, c->i);
	c->i++;
	return *a != 0;
}

/* Evaluate negation. */
int cx_not(struct cx *c)
{
	if (cx_is(c, c->i, "!") && !cx_op(c, c->i)) {
		int r;
		if (++c->depth > HIBR_DEPTH) {
			c->bad = 1;
			c->i = c->n;
			return 0;
		}
		c->i++;
		r = !cx_not(c);
		c->depth--;
		return r;
	}
	return cx_prim(c);
}

/* Evaluate a conjunction, skipping the right side once the answer is known. */
int cx_and(struct cx *c)
{
	int v = cx_not(c), r;

	while (cx_op(c, c->i) && !strcmp(cx_op(c, c->i), "&&")) {
		c->i++;
		if (!v)
			c->skip++;
		r = cx_not(c);
		if (!v)
			c->skip--;
		else
			v = r;
	}
	return v;
}

/* Evaluate a disjunction, skipping the right side once the answer is known. */
int cx_or(struct cx *c)
{
	int v = cx_and(c), r;

	while (cx_op(c, c->i) && !strcmp(cx_op(c, c->i), "||")) {
		c->i++;
		if (v)
			c->skip++;
		r = cx_and(c);
		if (v)
			c->skip--;
		else
			v = r;
	}
	return v;
}

/* Execute a [[ ]] conditional. */
int ex_cond(sh *s, node *n)
{
	amark m = ar_mark(s->xa);
	vec *items = vb_get(s);
	struct cx c;
	word *w;
	int v;

	for (w = n->w; w; w = w->nx)
		v_add(items, w);
	c.s = s;
	c.it = (word **)items->p;
	c.n = items->n;
	c.i = 0;
	c.bad = 0;
	c.skip = 0;
	c.depth = 0;
	v = c.n ? cx_or(&c) : 0;
	if (c.i < c.n && !c.bad) {
		lg(HIBR_LERR, "[[: unexpected '%s'", cx_op(&c, c.i) ? cx_op(&c, c.i) :
				(w_lit(c.it[c.i]) ? w_lit(c.it[c.i]) : "operand"));
		c.bad = 1;
	}
	vb_put(s, items);
	ar_rel(s->xa, m);
	if (s->quit || s->stop) {
		lg(HIBR_LDBG, "[[ ]] stopped the shell: its status stands, whatever ! made of the answer (Gitea #734)");
		return s->st = s->st ? s->st : 1;
	}
	return s->st = c.bad ? 2 : (v ? 0 : 1);
}

/* Print a select menu, in columns when the terminal has room for them. */
void sel_show(vec *o, int cols)
{
	size_t i, item = 0, n = o->n, idxw = 1, rows, ncol, r, c, k;
	str num;

	for (i = 10; i <= n; i *= 10)
		idxw++;
	for (i = 0; i < n; i++) {
		size_t l = strlen((char *)o->p[i]);
		if (l > item)
			item = l;
	}
	ncol = (size_t)cols / (idxw + 2 + item + 2);
	if (!ncol)
		ncol = 1;
	rows = (n + ncol - 1) / ncol;
	if (rows <= 1) {
		rows = n;
		ncol = 1;
	} else {
		ncol = (n + rows - 1) / rows;
	}
	for (r = 0; r < rows; r++) {
		for (c = 0; c < ncol; c++) {
			k = c * rows + r;
			if (k >= n)
				continue;
			s_init(&num);
			s_num(&num, (long)k + 1);
			fprintf(stderr, "%*s) %-*s", (int)idxw, num.p,
				c + 1 < ncol ? (int)item + 2 : 0,
				(char *)o->p[k]);
			s_free(&num);
		}
		fputc('\n', stderr);
	}
}

/* Run a select loop: show the numbered menu, read a choice into the variable
   and REPLY, and run the body until it breaks or input ends. */
int ex_select(sh *s, node *n, int t)
{
	amark m = ar_mark(s->xa);
	vec o = { 0, 0, 0 };
	word *w;
	size_t i;
	int st = 0, show = 1;
	str line;
	char c;
	ssize_t got;
	const char *ps3;
	long k;

	if (n->f)
		for (w = n->w; w; w = w->nx)
			xwb(s, w, &o);
	else
		for (i = 0; i < (size_t)s->ac; i++)
			v_add(&o, s->av[i]);
	if (!o.n) {
		lg(HIBR_LDBG, "select over nothing: no prompt, no read");
		ar_rel(s->xa, m);
		return s->st = 0;
	}
	for (;;) {
		if (show)
			sel_show(&o, ed_cols());
		show = 0;
		ps3 = hibr_get(s, "PS3");
		fputs(ps3 ? ps3 : "#? ", stderr);
		fflush(stderr);
		s_init(&line);
		while ((got = read(0, &c, 1)) == 1 && c != '\n')
			s_ch(&line, c);
		if (got != 1 && !line.n) {
			s_free(&line);
			fputc('\n', stdout);
			st = HIBR_FAIL;
			break;
		}
		hibr_set(s, "REPLY", line.p ? line.p : "", 0);
		if (!line.n) {
			show = 1;
			s_free(&line);
			continue;
		}
		k = atol(line.p);
		v_assign(s, n->s, k >= 1 && (size_t)k <= o.n ? (char *)o.p[k - 1] : "", 0, 1);
		s_free(&line);
		s->tst = t;
		st = ex(s, n->r);
		if (s->brk) {
			s->brk--;
			break;
		}
		if (s->cont) {
			s->cont--;
			if (s->cont)
				break;
		}
		if (s->quit || s->stop || s->ret)
			break;
	}
	v_free(&o);
	ar_rel(s->xa, m);
	return s->st = st;
}

/* Execute any AST node. */
int ex(sh *s, node *n)
{
	vec sv = { 0, 0, 0 };
	int st, t;

	if (!n)
		return s->st;
	if (s->quit || s->stop || s->ret || s->brk || s->cont)
		return s->st;
	if (tr_pending()) {
		tr_run(s);
		if (s->quit || s->stop)
			return s->st;
	}
	t = s->tst;
	s->tst = 0;
	switch (n->k) {
	case N_CMD:
		return ex_chk(s, ex_cmd(s, n), t);
	case N_SEQ:
		s->tst = t;
		while (n->r && n->r->k == N_SEQ) {
			ex(s, n->l);
			s->tst = t;
			n = n->r;
		}
		ex(s, n->l);
		s->tst = t;
		return ex(s, n->r);
	case N_AND:
		s->tst = 1;
		st = ex(s, n->l);
		if (st)
			return st;
		s->tst = t;
		return ex(s, n->r);
	case N_OR:
		s->tst = 1;
		st = ex(s, n->l);
		if (!st)
			return st;
		s->tst = t;
		return ex(s, n->r);
	case N_NOT:
		s->tst = 1;
		st = ex(s, n->l);
		if (s->quit || s->stop || s->ret)
			return s->st = st;
		lg(HIBR_LDBG, "an inverted status never trips errexit");
		return s->st = st ? 0 : 1;
	case N_PIPE:
		s->ln = n->ln;
		st = ex_pipe(s, n, t);
		if ((s->sopt & O_PIPEFAIL) && !(st == 124 && s->pfs == 124))
			st = ex_pfail(s, st);
		ex_chk(s, st ? st : s->pfs, t);
		return st;
	case N_BG:
		return ex_bg(s, n);
	case N_SUB:
		s->ln = n->ln;
		return ex_chk(s, ex_psone(s, ex_sub(s, n, t)), t);
	case N_GRP:
		s->ln = n->ln;
		if (rd_do(s, n->rd, &sv) != HIBR_OK) {
			rd_undo(&sv);
			return s->st = HIBR_FAIL;
		}
		s->tst = t;
		st = ex(s, n->l);
		s->tst = 0;
		rd_undo(&sv);
		return st;
	case N_IF:
		s->ln = n->ln;
		if (rd_do(s, n->rd, &sv) != HIBR_OK) {
			rd_undo(&sv);
			return s->st = HIBR_FAIL;
		}
		s->tst = 1;
		st = ex(s, n->l);
		s->tst = t;
		if (!(s->quit || s->stop || s->ret))
			st = st == 0 ? ex(s, n->r) : (n->x ? ex(s, n->x) : 0);
		rd_undo(&sv);
		return s->st = st;
	case N_WHILE:
	case N_UNTIL:
	case N_FOR:
	case N_CFOR:
	case N_SELECT:
		s->ln = n->ln;
		if (rd_do(s, n->rd, &sv) != HIBR_OK) {
			rd_undo(&sv);
			return s->st = HIBR_FAIL;
		}
		ex_loops++;
		st = n->k == N_FOR ? ex_for(s, n, t) :
		     n->k == N_CFOR ? ex_cfor(s, n, t) :
		     n->k == N_SELECT ? ex_select(s, n, t) : ex_loop(s, n, t);
		ex_loops--;
		rd_undo(&sv);
		return st;
	case N_ARITH: {
		long v;
		s->ln = n->ln;
		if (rd_do(s, n->rd, &sv) != HIBR_OK) {
			rd_undo(&sv);
			return s->st = HIBR_FAIL;
		}
		v = ax_text(s, n->w->p);
		rd_undo(&sv);
		if (s->xerr) {
			s->xerr = 0;
			return s->st = ex_psone(s, HIBR_FAIL);
		}
		return s->st = ex_psone(s, v ? 0 : 1);
	}
	case N_COND:
		s->ln = n->ln;
		if (rd_do(s, n->rd, &sv) != HIBR_OK) {
			rd_undo(&sv);
			return s->st = HIBR_FAIL;
		}
		st = ex_cond(s, n);
		rd_undo(&sv);
		return ex_chk(s, ex_psone(s, st), t);
	case N_CASE:
		s->ln = n->ln;
		if (rd_do(s, n->rd, &sv) != HIBR_OK) {
			rd_undo(&sv);
			return s->st = HIBR_FAIL;
		}
		st = ex_case(s, n, t);
		rd_undo(&sv);
		return st;
	case N_FUNC:
		return s->st = fn_add(s, n);
	case N_TIME:
		s->ln = n->ln;
		return ex_time(s, n, t);
	}
	lg(HIBR_LERR, "internal: unknown node kind %d", n->k);
	return s->st = HIBR_FAIL;
}
