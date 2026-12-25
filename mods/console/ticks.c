#include "cn.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

node *fn_find(sh *s, const char *nm);
int b_slowest(sh *s, int ac, char **av);

/* The desktop's tickers as an iterator (`console ticks start|next`): the
   script calls each, and what it did around each call -- who is running,
   the stall evidence cleared, `slowest` armed, the time taken, whether the
   function is there -- is done here, where it was a dozen script commands
   a ticker, 14% of a frame. The names are the list as it stood at start,
   so a ticker registered during the pass waits for the next one. */
static vec ck_nm;
static size_t ck_i;
static char *ck_cur, *ck_ms;
static long long ck_t0, ck_bud = 1000;
static int ck_all;

/* Microseconds on the monotonic clock. */
long long ck_us(void)
{
	struct timespec t;

	clock_gettime(CLOCK_MONOTONIC, &t);
	return (long long)t.tv_sec * 1000000 + t.tv_nsec / 1000;
}

/* Forget the pass: its names, the one running, and who is running. */
void ck_clear(sh *s)
{
	size_t i;

	for (i = 0; i < ck_nm.n; i++)
		free(ck_nm.p[i]);
	v_free(&ck_nm);
	ck_i = 0;
	free(ck_cur);
	ck_cur = 0;
	if (s) {
		hibr_set(s, "DT_WHO", "", 0);
		return;
	}
	free(ck_ms);
	ck_ms = 0;
}

/* Hand one line to the script: into the slot when bound, printed otherwise. */
void ck_say(sh *s, const char *l)
{
	hibr_ret(s, l);
	if (!s->bind)
		printf("%s\n", l);
}

/* console ticks start MS ALL NAME...: a new pass over these names, a ticker
   reported when it took MS's budget in microseconds (1000) or ALL is
   `all`, and `slowest` armed at MS milliseconds for each. */
int ck_start(sh *s, int ac, char **av)
{
	int i;

	if (ac < 5) {
		lg(HIBR_LERR, "usage: console ticks start MS all|- NAME...");
		return 2;
	}
	ck_clear(s);
	free(ck_ms);
	ck_ms = xs(av[3]);
	ck_all = !strcmp(av[4], "all");
	for (i = 5; i < ac; i++)
		v_add(&ck_nm, xs(av[i]));
	lg(HIBR_LDBG, "ticks: a pass over %d", ac - 5);
	return HIBR_OK;
}

/* console ticks next: the next ticker to call, or status 1 when the pass is
   over. A plain name is the desktop's own, to be called. A line with tabs is
   one of three: `slow NAME US` for the ticker just run, given before the
   next so its evidence is still its own; `own NAME OWNER` for an
   installable's, called through the seam; `gone NAME` for one whose
   function is not here, for the script to ask about. */
int ck_next(sh *s)
{
	str l;
	const char *o;
	char *k[1], *sl[3];
	char *nm;
	long long us;

	if (ck_cur) {
		us = ck_us() - ck_t0;
		hibr_set(s, "DT_WHO", "", 0);
		nm = ck_cur;
		ck_cur = 0;
		if (ck_all || us >= ck_bud) {
			s_init(&l);
			s_fmt(&l, "slow\t%s\t%lld", nm, us);
			ck_say(s, l.p);
			s_free(&l);
			free(nm);
			return HIBR_OK;
		}
		free(nm);
	}
	if (ck_i >= ck_nm.n) {
		ck_clear(s);
		return HIBR_FAIL;
	}
	nm = ck_nm.p[ck_i++];
	k[0] = nm;
	o = hibr_getp(s, "DT_TICKOWN", k, 1);
	s_init(&l);
	if (o && *o) {
		s_fmt(&l, "own\t%s\t%s", nm, o);
	} else if (!fn_find(s, nm)) {
		s_fmt(&l, "gone\t%s", nm);
		ck_say(s, l.p);
		s_free(&l);
		return HIBR_OK;
	} else {
		s_cat(&l, nm);
	}
	hibr_set(s, "DT_WHO", nm, 0);
	hibr_set(s, "DT_SPENTWHY", "", 0);
	sl[0] = "slowest";
	sl[1] = "on";
	sl[2] = ck_ms ? ck_ms : "50";
	b_slowest(s, 3, sl);
	ck_cur = xs(nm);
	ck_say(s, l.p);
	s_free(&l);
	ck_t0 = ck_us();
	return HIBR_OK;
}

/* console ticks start|next. */
int ck_verb(sh *s, int ac, char **av)
{
	if (ac >= 3 && !strcmp(av[2], "start"))
		return ck_start(s, ac, av);
	if (ac == 3 && !strcmp(av[2], "next"))
		return ck_next(s);
	lg(HIBR_LERR, "usage: console ticks start MS all|- NAME... | next");
	return 2;
}
