#include "pri.h"
#include <ctype.h>
#include <errno.h>
#include <limits.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

volatile sig_atomic_t *tr_pend;
volatile sig_atomic_t tr_any;
extern volatile sig_atomic_t g_hup, g_int;
int tr_n;
extern volatile sig_atomic_t jc_chld;

/* Record that a trapped signal arrived -- and, for a child that has gone,
   that there is something to reap. Reaping cannot happen here: a handler may
   only set a flag, and waitpid in one would race whatever the shell was in
   the middle of. jc_chld is read at the end of every command, which costs a
   load and fires exactly when a child has actually exited. */
void on_trap(int sig)
{
	if (tr_pend && sig > 0 && sig < tr_n)
		tr_pend[sig] = 1;
	if (sig == SIGCHLD)
		jc_chld = 1;
	tr_any = 1;
}

/* Whether a signal was already ignored before this shell touched it: 0 not
   asked yet, 1 it was, 2 it was not. A shell may not un-ignore a signal its
   parent ignored -- POSIX says so and bash keeps to it -- so `trap` has to
   know, and it is the only thing that can tell `trap -- '' SIGTSTP` (the
   parent's doing) from nothing at all.

   Asked lazily, and cached, because a shell that never mentions a signal
   should not pay for sixty-four sigaction calls at startup: that is 32 us
   against a 1.16 ms startup, which is the second thing this shell is
   measured on. The price of lazy is that anything in *this* shell which
   changes a disposition must ask first, or it would read its own work as
   the parent's -- jc_init, which ignores four for job control, and
   tr_init's own SIGCHLD. Those two are the only ones in the parent; every
   other signal() call in the tree is after a fork. */
static signed char tr_was[NSIG];

/* Whether this signal arrived ignored, asked once. */
int tr_wasign(int sig)
{
	struct sigaction old;

	if (sig <= 0 || sig >= NSIG)
		return 0;
	if (!tr_was[sig]) {
		if (sigaction(sig, 0, &old) < 0)
			tr_was[sig] = 2;
		else
			tr_was[sig] = old.sa_handler == SIG_IGN ? 1 : 2;
	}
	return tr_was[sig] == 1;
}

/* A child's own signals, as bash leaves them: INT and QUIT -- and with job
   control the stop signals -- back to their default, unless the shell was
   started with one ignored or the script ignores it with trap ''. One
   place for what six forks each did by hand, and did unconditionally
   (Gitea #446). */
void tr_child(sh *s, int jc)
{
	int sigs[] = { SIGINT, SIGQUIT, SIGTSTP, SIGTTIN, SIGTTOU };
	int i, n = jc ? 5 : 2, g;

	for (i = 0; i < n; i++) {
		g = sigs[i];
		if (tr_wasign(g)) {
			signal(g, SIG_IGN);
			continue;
		}
		if (s->trap && g < tr_n && s->trap[g] && !*s->trap[g])
			continue;
		signal(g, SIG_DFL);
	}
}

/* A simple command run in the background by a shell without job control
   ignores INT and QUIT, as bash's does, unless a parent had them set
   otherwise on entry -- asked first, so the cache keeps what the shell was
   given rather than what this child is about to set. */
void tr_bgign(sh *s)
{
	(void)s;
	tr_wasign(SIGINT);
	tr_wasign(SIGQUIT);
	signal(SIGINT, SIG_IGN);
	signal(SIGQUIT, SIG_IGN);
}

/* Allocate the trap and pending tables. */
void tr_init(sh *s)
{
	struct sigaction sa;
	int i;

	tr_n = NSIG;
	tr_pend = xm((size_t)tr_n * sizeof *tr_pend);
	s->trap = xm((size_t)(tr_n + 1) * sizeof *s->trap);
	for (i = 0; i < tr_n; i++) {
		tr_pend[i] = 0;
		s->trap[i] = 0;
	}
	s->trap[tr_n] = 0;
	/* Every shell, not only an interactive one: a long-running script is
	   exactly what accumulates children nobody has waited for, and until
	   0.99.91 the only thing that reaped them was starting another
	   background job -- so a burst of three left three zombies until the
	   next one, and a desktop collected one an hour (Gitea #123).
	   SA_RESTART so an ordinary read or wait resumes; select and pselect
	   do not restart whatever is asked, which costs a module's wait one
	   early return per child exit and nothing else. */
	tr_wasign(SIGCHLD);
	memset(&sa, 0, sizeof sa);
	sa.sa_handler = on_trap;
	sa.sa_flags = SA_RESTART;
	sigaction(SIGCHLD, &sa, 0);
}

/* True when a trapped signal is waiting to be handled. */
int tr_pending(void)
{
	return tr_any != 0;
}

/* Whether one signal has arrived and its trap not yet run. */
int tr_ispend(int sig)
{
	return tr_pend && sig > 0 && sig < tr_n && tr_pend[sig];
}

/* A trapped signal other than SIGCHLD that has arrived and not yet run,
   or 0: what makes wait return at once with 128 and its number, as POSIX
   asks, so the trap runs next (Gitea #445). */
int tr_waitsig(sh *s)
{
	int i;

	if (g_hup)
		return SIGHUP;
	if (g_int && s->it) {
		lg(HIBR_LDBG, "^C ends wait and gives up the line");
		s->stop = 1;
		ex_abline = 1;
		return SIGINT;
	}
	if (!tr_any || !s->trap || !tr_pend)
		return 0;
	for (i = 1; i < tr_n; i++)
		if (tr_pend[i] && i != SIGCHLD && s->trap[i] && *s->trap[i])
			return i;
	return 0;
}

/* While the CHLD trap runs, the job reaping waits, so what it counts is the
   trap's own children and they can be forgotten; a child reaped later asks
   for the trap itself, since its signal may have gone with those. */
int tr_inchld;
void tr_chldmark(void)
{
	if (tr_inchld || !tr_pend)
		return;
	tr_pend[SIGCHLD] = 1;
	tr_any = 1;
}

/* Run the handlers for every signal that has arrived. */
void tr_run(sh *s)
{
	int i, n, ost = s->st;
	char *cmd;

	if (g_hup)
		sh_hupnow(s);
	tr_any = 0;
	if (!s->trap || !tr_pend)
		return;
	for (i = 1; i < tr_n; i++) {
		if (!tr_pend[i] || (i == SIGCHLD && tr_inchld))
			continue;
		tr_pend[i] = 0;
		cmd = s->trap[i];
		if (!cmd || !*cmd)
			continue;
		n = 1;
		if (i == SIGCHLD) {
			if (s->jobs.n)
				jc_poll(s, 0);
			n = jc_gone;
			jc_gone = 0;
		}
		tr_inchld = i == SIGCHLD;
		while (n-- > 0) {
			lg(HIBR_LDBG, "running trap for signal %d", i);
			hibr_run(s, cmd);
			/* A trap's own failure does not stop the script, which
			   is what this clear is for -- but a `set -n` inside
			   one means the script has asked to stop running, so
			   that stop is kept. */
			if (!s->noexec)
				s->stop = 0;
			if (s->quit) {
				lg(HIBR_LDBG, "the trap for signal %d exits, with status %d", i, s->st);
				tr_inchld = 0;
				return;
			}
		}
		if (i == SIGCHLD) {
			lg(HIBR_LDBG, "children the CHLD trap ran are not counted");
			tr_inchld = 0;
			jc_gone = 0;
			tr_pend[i] = 0;
		}
	}
	s->st = ost;
}

/* Set in a forked child, whose inherited ERR trap is listed but not run. */
static int tr_errkid;

/* Forget an inherited exit trap in a freshly forked child. */
void tr_fork(sh *s)
{
	int i;

	/* A trap's handler is the parent's: a child takes each trapped
	   signal's default back, as bash's subshells do, and forgets what was
	   pending for it. An ignore set with trap '' stays, and SIGCHLD keeps
	   the handler the shell's own reaping needs. */
	if (s->trap && tr_pend)
		for (i = 1; i < tr_n; i++)
			if (s->trap[i] && *s->trap[i] && i != SIGCHLD) {
				signal(i, SIG_DFL);
				tr_pend[i] = 0;
			}
	/* The parent's children are not this one's, so a flag inherited set
	   would send it to waitpid for pids it cannot wait for. Harmless --
	   ECHILD marks nothing -- but there is no reason to go. */
	jc_chld = 0;
	tr_errkid = 1;
	tr_hupdfl();
	if (s->etrap)
		lg(HIBR_LDBG, "subshell keeps the ERR trap listed and runs it only if set again");
	if (!s->trap || !s->trap[0])
		return;
	lg(HIBR_LDBG, "subshell forgets the inherited exit trap");
	free(s->trap[0]);
	s->trap[0] = 0;
}

/* In a forked child, put a hangup back to its default when it is only the
   interactive shell's own handler: a subshell, a $( ) or a pipeline stage
   has no history to save, and a child that caught it could not be hung up
   at all. A trap the script set on HUP is tr_fork's to reset, and an ignore
   stays. */
void tr_hupdfl(void)
{
	struct sigaction cur;

	g_hup = 0;
	if (sigaction(SIGHUP, 0, &cur) == 0 && cur.sa_handler == on_hup)
		signal(SIGHUP, SIG_DFL);
}

/* Forget the parent's jobs in a child that is a subshell of its own -- a
   ( ), a background job, a compound pipeline stage -- as bash does; a
   command substitution and a simple pipeline stage keep them, so
   `$(jobs)` and `jobs | wc -l` answer about the shell (Gitea #445). A wait
   on one the child inherited finds no children and marks it done. */
void tr_nojobs(sh *s)
{
	while (s->jobs.n)
		jc_drop(s, (job *)s->jobs.p[0]);
}

/* Run the exit trap, if one is set, then write the counts of the diagnostics this process collapsed. */
void tr_exit(sh *s)
{
	char *cmd;

	if (tr_pending())
		tr_run(s);
	cmd = s->trap ? s->trap[0] : 0;
	if (cmd) {
		s->trap[0] = 0;
		if (*cmd) {
			s->quit = 0;
			s->stop = 0;
			lg(HIBR_LDBG, "running exit trap");
			hibr_run(s, cmd);
			s->quit = 1;
		}
		free(cmd);
	}
	lg_end();
}

/* Run the error trap for a failed command. */
void tr_err(sh *s, int st)
{
	char *cmd = s->etrap;
	int ost = s->st;

	if (!cmd || s->intry || tr_errkid)
		return;
	s->etrap = 0;
	s->st = st;
	lg(HIBR_LDBG, "running error trap for status %d", st);
	hibr_run(s, cmd);
	if (!s->noexec)
		s->stop = 0;
	s->st = ost;
	s->etrap = cmd;
}

/* Report a failure with a message other code can read. */
int b_fail(sh *s, int ac, char **av)
{
	int i = 1, st = 1;
	str b;

	if (ac > 2 && !strcmp(av[1], "-s")) {
		st = atoi(av[2]);
		i = 3;
	}
	s_init(&b);
	for (; i < ac; i++) {
		if (b.n)
			s_ch(&b, ' ');
		s_cat(&b, av[i]);
	}
	hibr_set(s, "ERRMSG", b.p ? b.p : "", 0);
	lg(HIBR_LDBG, "fail: %s", b.p ? b.p : "");
	s_free(&b);
	if (s->dep)
		s->ret = 1;
	return s->st = st;
}

/* Run a command, catching failure instead of propagating it. */
int b_try(sh *s, int ac, char **av)
{
	str cmd;
	int i, oi = s->intry, st;

	if (ac < 2) {
		lg(HIBR_LERR, "usage: try command [args...]");
		return 2;
	}
	hibr_set(s, "ERRMSG", "", 0);
	s_init(&cmd);
	for (i = 1; i < ac; i++) {
		if (cmd.n)
			s_ch(&cmd, ' ');
		s_sq(&cmd, av[i]);
	}
	s->intry = 1;
	hibr_run(s, cmd.p);
	st = s->st;
	s->intry = oi;
	s->stop = 0;
	s_free(&cmd);
	hibr_set(s, "ERR", st ? "1" : "0", 0);
	{
		str n;
		s_init(&n);
		s_num(&n, (long)st);
		hibr_set(s, "ERRSTATUS", n.p, 0);
		s_free(&n);
	}
	lg(HIBR_LTRC, "try caught status %d", st);
	return s->st = HIBR_OK;
}

/* Run the debug trap before a command, keeping the shell's state intact. */
void tr_debug(sh *s, const char *what)
{
	char *cmd = s->dtrap;
	int ost, ostop, obind, oxerr, obrk, ocont, oret;

	if (!cmd)
		return;
	ost = s->st;
	ostop = s->stop;
	obind = s->bind;
	oxerr = s->xerr;
	obrk = s->brk;
	ocont = s->cont;
	oret = s->ret;
	s->dtrap = 0;
	if (what)
		hibr_set(s, "CMD", what, 0);
	hibr_run(s, cmd);
	s->dtrap = cmd;
	s->st = ost;
	s->stop = ostop;
	s->bind = obind;
	s->xerr = oxerr;
	s->brk = obrk;
	s->cont = ocont;
	s->ret = oret;
}

/* Run the return trap a function set for itself, then forget it. */
void tr_return(sh *s)
{
	char *cmd = s->rtrap;
	int ost, ostop, obrk, ocont, oret;

	if (!cmd)
		return;
	ost = s->st;
	ostop = s->stop;
	obrk = s->brk;
	ocont = s->cont;
	oret = s->ret;
	s->rtrap = 0;
	hibr_run(s, cmd);
	free(cmd);
	s->st = ost;
	s->stop = ostop;
	s->brk = obrk;
	s->cont = ocont;
	s->ret = oret;
}

/* Translate a signal name or number, with EXIT as slot zero. */
int tr_sig(const char *nm)
{
	const struct signm *sm;
	const char *p;

	if (isdigit((unsigned char)nm[0])) {
		for (p = nm; isdigit((unsigned char)*p); p++)
			;
		return *p ? -1 : atoi(nm);
	}
	if (!strcasecmp(nm, "EXIT") || !strcmp(nm, "0"))
		return 0;
	if (!strcasecmp(nm, "ERR"))
		return -2;
	if (!strcasecmp(nm, "DEBUG"))
		return -3;
	if (!strcasecmp(nm, "RETURN"))
		return -4;
	if (!strncasecmp(nm, "SIG", 3))
		nm += 3;
	for (sm = jc_sigs; sm->nm; sm++)
		if (!strcasecmp(sm->nm, nm))
			return sm->sig;
	return -1;
}

/* Print one trap as a line that reads back in, an inherited ignore included; g is a signal, or -2 ERR, -3 DEBUG, -4 RETURN. */
void tr_show(sh *s, int g)
{
	const struct signm *sm;
	const char *cm, *nm = 0;
	str o;

	if (g < 0) {
		cm = g == -2 ? s->etrap : g == -3 ? s->dtrap : s->rtrap;
		nm = g == -2 ? "ERR" : g == -3 ? "DEBUG" : "RETURN";
	} else {
		cm = s->trap[g];
		if (!cm && g && tr_wasign(g))
			cm = "";
		if (!g)
			nm = "EXIT";
		for (sm = jc_sigs; g && sm->nm; sm++)
			if (sm->sig == g)
				nm = sm->nm;
	}
	if (!cm)
		return;
	s_init(&o);
	s_cat(&o, "trap -- ");
	if (!strcmp(cm, "'"))
		s_cat(&o, "\\'");
	else
		s_sq(&o, cm);
	s_ch(&o, ' ');
	if (g > 0 && nm)
		s_cat(&o, "SIG");
	if (nm)
		s_cat(&o, nm);
	else
		s_num(&o, g);
	puts(o.p);
	s_free(&o);
}

/* Set, clear or list signal handlers. */
int b_trap(sh *s, int ac, char **av)
{
	int i, sig, reset = 0;
	const char *cmd;
	struct sigaction sa;

	if (!s->trap)
		tr_init(s);
	/* `trap -p` lists, and `--` ends the options -- both needed for the
	   one thing the listing is *for*: `eval "$(trap -p)"` putting back
	   what was found. Without them the output could not be read back at
	   all, since every line of it begins `trap -- '...'`, so the ignores
	   #151 is about were only half the reason the round trip did not
	   work. `-p` with signal names after it lists only those, as bash
	   does. */
	if (ac > 1 && !strcmp(av[1], "-p")) {
		if (ac == 2) {
			ac = 1;
		} else {
			int k;
			for (k = 2; k < ac; k++) {
				int g = tr_sig(av[k]);
				if (g < -4 || g == -1 || g >= tr_n) {
					lg(HIBR_LERR, "trap: %s: unknown "
					   "signal", av[k]);
					return HIBR_FAIL;
				}
				tr_show(s, g);
			}
			return HIBR_OK;
		}
	} else if (ac > 1 && !strcmp(av[1], "--")) {
		int k;
		for (k = 1; k + 1 < ac; k++)
			av[k] = av[k + 1];
		ac--;
		if (ac == 1)
			return HIBR_OK;
	}
	if (ac == 1) {
		for (i = 0; i < tr_n; i++)
			tr_show(s, i);
		tr_show(s, -3);
		tr_show(s, -2);
		tr_show(s, -4);
		return HIBR_OK;
	}
	cmd = av[1];
	i = 2;
	if (!strcmp(cmd, "-") && ac == 2) {
		lg(HIBR_LERR, "trap: usage: trap [-lp] [[arg] signal_spec ...]");
		return 2;
	}
	if (!strcmp(cmd, "-")) {
		reset = 1;
	} else if (ac == 2 && tr_sig(cmd) != -1) {
		lg(HIBR_LDBG, "trap %s alone resets it, as bash does", cmd);
		reset = 1;
		i = 1;
	} else if (isdigit((unsigned char)cmd[0]) && tr_sig(cmd) != -1) {
		lg(HIBR_LDBG, "trap with a number first resets each condition, as POSIX says");
		reset = 1;
		i = 1;
	} else if (ac == 2) {
		lg(HIBR_LERR, "trap: a signal name is required");
		return 2;
	}
	for (; i < ac; i++) {
		sig = tr_sig(av[i]);
		if (sig == -2) {
			free(s->etrap);
			s->etrap = reset || !*cmd ? 0 : xs(cmd);
			tr_errkid = 0;
			continue;
		}
		if (sig == -3) {
			free(s->dtrap);
			s->dtrap = reset || !*cmd ? 0 : xs(cmd);
			continue;
		}
		if (sig == -4) {
			free(s->rtrap);
			s->rtrap = reset || !*cmd ? 0 : xs(cmd);
			continue;
		}
		if (sig < 0 || sig >= tr_n) {
			lg(HIBR_LERR, "trap: %s: unknown signal", av[i]);
			return HIBR_FAIL;
		}
		/* A signal the parent left ignored can be neither trapped nor
		   reset, silently -- POSIX, and what bash does: asked to trap
		   one, it says nothing, lists it as ignored still, and the
		   signal goes on doing nothing when it arrives. A script that
		   could un-ignore one would undo a decision made for it by
		   whatever started it, which is the whole point of the rule. */
		if (sig && tr_wasign(sig)) {
			lg(HIBR_LDBG, "signal %d arrived ignored; leaving it",
			   sig);
			continue;
		}
		free(s->trap[sig]);
		s->trap[sig] = reset ? 0 : xs(cmd);
		if (!sig)
			continue;
		memset(&sa, 0, sizeof sa);
		if (reset)
			sa.sa_handler = SIG_DFL;
		else if (!*cmd)
			sa.sa_handler = SIG_IGN;
		else
			sa.sa_handler = on_trap;
		/* CHLD keeps its handler whatever is asked of the trap, because
		   the handler is also what tells the shell a child is there to
		   reap -- cleared to SIG_DFL, a script that asked for no trap
		   would silently start leaving zombies again. The trap itself
		   is cleared above, so nothing of the script's runs; and
		   SIG_IGN on SIGCHLD would stop `wait` working at all, which
		   is why bash keeps its own handler here too. */
		if (sig == SIGCHLD) {
			sa.sa_handler = on_trap;
			sa.sa_flags = SA_RESTART;
		}
		if (sigaction(sig, &sa, 0) < 0) {
			lg(HIBR_LERR, "trap: %s: %s", av[i], strerror(errno));
			return HIBR_FAIL;
		}
		lg(HIBR_LDBG, "trap on signal %d %s", sig,
		   reset ? "cleared" : "installed");
	}
	return HIBR_OK;
}

/* The control character \cX names, as bash makes it: \c? is DEL, anything else X & 0x1f. */
int pf_ctl(int c)
{
	return c == '?' ? 0x7f : toupper((unsigned char)c) & 0x1f;
}

/* \uHHHH or \UHHHHHHHH at p, as bash reads it: up to that many digits, written
   in UTF-8 past what Unicode allows too, and a backslash and the letter for none. */
const char *pf_uni(str *o, const char *p, int fl)
{
	int max = *p == 'u' ? 4 : 8, i, h;
	unsigned v = 0;

	for (i = 0; i < max && isxdigit((unsigned char)p[1 + i]); i++) {
		h = p[1 + i];
		v = v * 16 + (unsigned)(h <= '9' ? h - '0' : (h | 32) - 'a' + 10);
	}
	if (!i) {
		if (fl & (PF_OCT | PF_OCTB))
			lg(HIBR_LERR, "printf: missing unicode digit for \\%c", *p);
		s_ch(o, '\\');
		s_ch(o, *p);
		return p + 1;
	}
	if (v > 0x7FFFFFFFu)
		return p + 1 + i;
	if (v <= 0x10FFFF) {
		u8put(o, v);
	} else if (v < 0x200000) {
		s_ch(o, (int)(0xF0 | (v >> 18)));
		s_ch(o, (int)(0x80 | ((v >> 12) & 63)));
		s_ch(o, (int)(0x80 | ((v >> 6) & 63)));
		s_ch(o, (int)(0x80 | (v & 63)));
	} else if (v < 0x4000000) {
		s_ch(o, (int)(0xF8 | (v >> 24)));
		s_ch(o, (int)(0x80 | ((v >> 18) & 63)));
		s_ch(o, (int)(0x80 | ((v >> 12) & 63)));
		s_ch(o, (int)(0x80 | ((v >> 6) & 63)));
		s_ch(o, (int)(0x80 | (v & 63)));
	} else {
		s_ch(o, (int)(0xFC | (v >> 30)));
		s_ch(o, (int)(0x80 | ((v >> 24) & 63)));
		s_ch(o, (int)(0x80 | ((v >> 18) & 63)));
		s_ch(o, (int)(0x80 | ((v >> 12) & 63)));
		s_ch(o, (int)(0x80 | ((v >> 6) & 63)));
		s_ch(o, (int)(0x80 | (v & 63)));
	}
	return p + 1 + i;
}

/* Expand backslash escapes into a buffer, as bash does where fl says:
   PF_STOP, \c ends the output (echo -e, %b); PF_OCT, \NNN is up to three
   octal digits, a leading 0 among them (a printf format, ${x@E}); PF_OCTB,
   \NNN and \0NNN both (%b); PF_CTL, \cX is a control character (${x@E}).
   \0NNN alone is echo -e's; \xHH and \e or \E are everyone's, and \" \? \'
   lose their backslash where PF_OCT is set. 1 when a \c ended it. */
int pf_esc(str *o, const char *p, int fl)
{
	int v, i, h;

	while (*p) {
		if (*p != '\\') {
			s_ch(o, *p++);
			continue;
		}
		p++;
		switch (*p) {
		case 'n': s_ch(o, '\n'); p++; break;
		case 't': s_ch(o, '\t'); p++; break;
		case 'r': s_ch(o, '\r'); p++; break;
		case 'a': s_ch(o, '\a'); p++; break;
		case 'b': s_ch(o, '\b'); p++; break;
		case 'f': s_ch(o, '\f'); p++; break;
		case 'v': s_ch(o, '\v'); p++; break;
		case 'e': case 'E': s_ch(o, 27); p++; break;
		case '\\': s_ch(o, '\\'); p++; break;
		case '"': case '?': case '\'':
			if (!(fl & PF_OCT))
				s_ch(o, '\\');
			s_ch(o, *p++);
			break;
		case 'c':
			if (fl & PF_STOP)
				return 1;
			if ((fl & PF_CTL) && p[1]) {
				s_ch(o, pf_ctl(p[1]));
				p += p[1] == '\\' && p[2] == '\\' ? 3 : 2;
				break;
			}
			s_ch(o, '\\');
			s_ch(o, 'c');
			p++;
			break;
		case 'x':
			v = 0;
			for (i = 0; i < 2 && isxdigit((unsigned char)p[1 + i]); i++) {
				h = p[1 + i];
				v = v * 16 + (h <= '9' ? h - '0' : (h | 32) - 'a' + 10);
			}
			if (!i) {
				s_ch(o, '\\');
				s_ch(o, *p++);
				break;
			}
			s_ch(o, v);
			p += 1 + i;
			break;
		case 'u': case 'U':
			p = pf_uni(o, p, fl);
			break;
		case '0':
			if (fl & PF_OCT)
				goto oct;
			p++;
			v = 0;
			for (i = 0; i < 3 && *p >= '0' && *p <= '7'; i++)
				v = v * 8 + (*p++ - '0');
			s_ch(o, v);
			break;
		case '1': case '2': case '3': case '4': case '5': case '6': case '7':
			if (!(fl & (PF_OCT | PF_OCTB))) {
				s_ch(o, '\\');
				s_ch(o, *p++);
				break;
			}
oct:
			v = 0;
			for (i = 0; i < 3 && *p >= '0' && *p <= '7'; i++)
				v = v * 8 + (*p++ - '0');
			s_ch(o, v);
			break;
		default:
			s_ch(o, '\\');
			if (*p)
				s_ch(o, *p++);
			break;
		}
	}
	return 0;
}

/* Largest width or precision requested by a conversion spec. */
size_t pf_wide(const char *spec)
{
	size_t w = 0, cur = 0;

	for (; *spec; spec++) {
		if (*spec >= '0' && *spec <= '9') {
			cur = cur * 10 + (size_t)(*spec - '0');
			if (cur > w)
				w = cur;
		} else {
			cur = 0;
		}
	}
	return w;
}

/* A numeric argument's value.  A leading quote means the code of the
   character after it, which POSIX asks of printf and scripts use to turn a
   character into a number; the character is read as UTF-8, as the rest of
   the shell reads text, so 'é is 233 as it is in bash in a UTF-8 locale. */
long pf_arg(const char *arg, int uns)
{
	unsigned cp = 0;

	if (!arg)
		return 0;
	if (*arg == '\'' || *arg == '"') {
		if (arg[1])
			u8dec(arg + 1, strlen(arg + 1), &cp);
		return (long)cp;
	}
	return uns ? (long)strtoul(arg, 0, 0) : strtol(arg, 0, 0);
}

/* A numeric argument read as bash reads it: what strtol takes, and
   anything left over said to be no number, with bad set for the status. */
long pf_num(const char *arg, int uns, int *bad)
{
	char *e;
	long v;

	if (!arg || !*arg || *arg == '\'' || *arg == '"')
		return pf_arg(arg, uns);
	v = uns ? (long)strtoul(arg, &e, 0) : strtol(arg, &e, 0);
	if (*e) {
		lg(HIBR_LERR, "printf: %s: invalid number", arg);
		*bad = 1;
	}
	return v;
}

/* A width or precision given as `*`: the next argument, kept to an int. */
void pf_star(str *spec, const char *arg, int prec, int *bad)
{
	long v = pf_num(arg, 0, bad);

	if (v < 0) {
		if (prec) {
			spec->n--;
			spec->p[spec->n] = 0;
			return;
		}
		s_ch(spec, '-');
		v = v == LONG_MIN ? LONG_MAX : -v;
	}
	if (v > INT_MAX)
		v = INT_MAX;
	s_num(spec, v);
}

/* Emit one conversion with its flags, width and precision. */
void pf_one(str *o, const char *spec, char cv, const char *arg, int *bad)
{
	str f;
	char *e;
	double dv;
	size_t room = pf_wide(spec) + 64;

	s_init(&f);
	s_cat(&f, spec);
	switch (cv) {
	case 'd':
	case 'i':
		s_cat(&f, "ld");
		s_grow(o, room);
		o->n += (size_t)sprintf(o->p + o->n, f.p, pf_num(arg, 0, bad));
		break;
	case 'u':
	case 'x':
	case 'X':
	case 'o':
		s_ch(&f, 'l');
		s_ch(&f, cv);
		s_grow(o, room);
		o->n += (size_t)sprintf(o->p + o->n, f.p,
					(unsigned long)pf_num(arg, 1, bad));
		break;
	case 'f':
	case 'e':
	case 'E':
	case 'g':
	case 'G':
		s_ch(&f, cv);
		s_grow(o, room + 320);
		dv = arg ? strtod(arg, &e) : 0.0;
		if (arg && *arg && *e) {
			lg(HIBR_LERR, "printf: %s: invalid number", arg);
			*bad = 1;
		}
		o->n += (size_t)sprintf(o->p + o->n, f.p, dv);
		break;
	case 'c':
		s_ch(&f, 'c');
		s_grow(o, room);
		o->n += (size_t)sprintf(o->p + o->n, f.p, arg ? arg[0] : 0);
		break;
	default:
		s_ch(&f, 's');
		s_grow(o, strlen(arg ? arg : "") + room);
		o->n += (size_t)sprintf(o->p + o->n, f.p, arg ? arg : "");
		break;
	}
	o->p[o->n] = 0;
	s_free(&f);
}

/* Write formatted output, recycling the format over the arguments. */
int b_printf(sh *s, int ac, char **av)
{
	str o, spec;
	const char *p;
	char *into = 0;
	int i = 2, used, bad = 0;

	if (ac > 2 && !strcmp(av[1], "-v")) {
		into = av[2];
		av += 2;
		ac -= 2;
	}
	if (ac > 2 && !strcmp(av[1], "--")) {
		av++;
		ac--;
	}
	if (ac < 2) {
		lg(HIBR_LERR, "printf: a format is required");
		return HIBR_FAIL;
	}
	s_init(&o);
	do {
		used = 0;
		for (p = av[1]; *p;) {
			if (*p != '%') {
				if (*p == '\\') {
					str t;
					const char *q = p;
					s_init(&t);
					while (*q && *q != '%')
						q++;
					{
						char *seg = xm((size_t)(q - p) + 1);
						memcpy(seg, p, (size_t)(q - p));
						seg[q - p] = 0;
						pf_esc(&t, seg, PF_OCT);
						free(seg);
					}
					s_add(&o, t.p ? t.p : "", t.n);
					s_free(&t);
					p = q;
					continue;
				}
				s_ch(&o, *p++);
				continue;
			}
			p++;
			if (*p == '%') {
				s_ch(&o, '%');
				p++;
				continue;
			}
			s_init(&spec);
			s_ch(&spec, '%');
			while (*p && strchr("-+ #0", *p))
				s_ch(&spec, *p++);
			if (*p == '*') {
				pf_star(&spec, i < ac ? av[i] : 0, 0, &bad);
				if (i < ac)
					used = 1;
				i++;
				p++;
			}
			while (isdigit((unsigned char)*p))
				s_ch(&spec, *p++);
			if (*p == '.') {
				s_ch(&spec, *p++);
				if (*p == '*') {
					pf_star(&spec, i < ac ? av[i] : 0, 1, &bad);
					if (i < ac)
						used = 1;
					i++;
					p++;
				}
				while (isdigit((unsigned char)*p))
					s_ch(&spec, *p++);
			}
			if (!*p) {
				s_add(&o, spec.p, spec.n);
				s_free(&spec);
				break;
			}
			if (*p == '(') {
				const char *cl = strchr(p, ')');
				str fm;
				time_t tv;
				struct tm *tmv;
				size_t got, cap;
				char *buf;
				if (!cl || cl[1] != 'T') {
					s_ch(&o, *p++);
					s_free(&spec);
					continue;
				}
				s_init(&fm);
				s_add(&fm, p + 1, (size_t)(cl - p - 1));
				tv = i < ac ? (time_t)atol(av[i]) : time(0);
				if (i < ac && !strcmp(av[i], "-1"))
					tv = time(0);
				tmv = localtime(&tv);
				cap = fm.n * 8 + 64;
				buf = xm(cap);
				got = strftime(buf, cap, fm.p ? fm.p : "", tmv);
				s_add(&o, buf, got);
				free(buf);
				s_free(&fm);
				s_free(&spec);
				if (i < ac)
					used = 1;
				i++;
				p = cl + 2;
				continue;
			}
			if (*p == 'q') {
				s_cat(&o, xquote(s, i < ac ? av[i] : "", 1));
				s_free(&spec);
				if (i < ac)
					used = 1;
				i++;
				p++;
				continue;
			}
			if (*p == 'b') {
				str t;
				int stop;
				s_init(&t);
				stop = pf_esc(&t, i < ac ? av[i] : "", PF_STOP | PF_OCTB);
				s_add(&o, t.p ? t.p : "", t.n);
				s_free(&t);
				s_free(&spec);
				if (stop) {
					used = 0;
					break;
				}
				if (i < ac)
					used = 1;
				i++;
				p++;
				continue;
			}
			pf_one(&o, spec.p, *p, i < ac ? av[i] : 0, &bad);
			s_free(&spec);
			if (i < ac)
				used = 1;
			i++;
			p++;
		}
	} while (i < ac && used);
	hibr_set(s, "RET", o.p ? o.p : "", 0);
	if (into) {
		if (bi_setk(s, into, s->amask ? s->amask[2] : 0,
			    o.p ? o.p : "") != HIBR_OK)
			bad = 2;
	} else if (!s->bind) {
		if (rd_gone("printf")) {
			bad = 1;
		} else {
			fwrite(o.p ? o.p : "", 1, o.n, stdout);
			if (ex_flushout("printf") != HIBR_OK)
				bad = 1;
		}
	}
	s_free(&o);
	return bad == 2 ? 2 : bad ? HIBR_FAIL : HIBR_OK;
}

/* Release the trap tables. */
void tr_fini(sh *s)
{
	int i;

	for (i = 0; s->trap && i < tr_n; i++)
		free(s->trap[i]);
	free(s->trap);
	s->trap = 0;
	free(s->etrap);
	s->etrap = 0;
	free(s->dtrap);
	s->dtrap = 0;
	free(s->rtrap);
	s->rtrap = 0;
	free((void *)tr_pend);
	tr_pend = 0;
}
