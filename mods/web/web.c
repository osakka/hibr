#define _GNU_SOURCE

#include "wb.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

void v_setp(sh *s, const char *nm, char **ks, int nk, const char *val);
void v_del(sh *s, const char *k);
long wb_ms(void);

const dp_api *wb_dp;

/* Say a result: into $RET, and printed unless := is taking it. */
void wb_say(sh *s, const char *t)
{
	hibr_ret(s, t);
	if (!s->bind)
		printf("%s\n", t);
}

/* Say a number. */
void wb_sayn(sh *s, long n)
{
	char b[32];

	snprintf(b, sizeof b, "%ld", n);
	wb_say(s, b);
}

/* Wait for a tab's page to finish loading, up to ms; whether it did. */
int wb_wait(wb_tab *t, long ms)
{
	long until = wb_ms() + ms;

	wb_events();
	while (wb_loading(t) && wb_ms() < until && wb_alive())
		wb_pump(50);
	return wb_loading(t) ? HIBR_FAIL : HIBR_OK;
}

/* The page's visible text, as a reader would copy it. */
int wb_text(sh *s, wb_tab *t)
{
	str o;
	int r;

	s_init(&o);
	r = wb_eval(t, "document.body ? document.body.innerText : ''", &o);
	if (r == HIBR_OK) {
		hibr_ret(s, o.p ? o.p : "");
		if (!s->bind) {
			fputs(o.p ? o.p : "", stdout);
			if (o.n && o.p[o.n - 1] != '\n')
				putchar('\n');
		}
	}
	s_free(&o);
	return r;
}

/* Every link on the page, address and text: printed a line each, tab
   between, or with := a map, r[i]["href"] and r[i]["text"]. */
int wb_links(sh *s, wb_tab *t)
{
	str o, line, key;
	jv *a, *e;
	size_t i;
	char *ks[2];

	s_init(&o);
	if (wb_eval(t, "JSON.stringify(Array.from(document.querySelectorAll("
		       "'a[href]')).map(a=>[a.href,(a.innerText||a.title||'')"
		       ".trim().replace(/\\s+/g,' ')]))", &o) != HIBR_OK) {
		s_free(&o);
		return HIBR_FAIL;
	}
	a = jv_parse(o.p ? o.p : "", o.n);
	s_free(&o);
	if (!a)
		return HIBR_FAIL;
	if (s->bind) {
		v_del(s, "RET");
		hibr_set(s, "RET", "", 0);
	}
	s_init(&line);
	s_init(&key);
	for (i = 0; i < a->v.n; i++) {
		e = a->v.p[i];
		if (s->bind) {
			key.n = 0;
			s_num(&key, (long)i);
			ks[0] = key.p;
			ks[1] = "href";
			v_setp(s, "RET", ks, 2, jv_str(jv_path(e, "0")));
			ks[1] = "text";
			v_setp(s, "RET", ks, 2, jv_str(jv_path(e, "1")));
		} else {
			line.n = 0;
			s_cat(&line, jv_str(jv_path(e, "0")));
			s_ch(&line, '\t');
			s_cat(&line, jv_str(jv_path(e, "1")));
			puts(line.p);
		}
	}
	s_free(&line);
	s_free(&key);
	jv_free(a);
	return HIBR_OK;
}

/* web draw t row col [h w] [-p pane]: the last frame into the display. */
int wb_drawcmd(sh *s, wb_tab *t, int ac, char **av)
{
	const char *pane = 0;
	int i, n = 0, v[4] = { 0, 0, -1, -1 };
	int prow = 0, pcol = 0, ph = 0, pw = 0;

	for (i = 3; i < ac; i++) {
		if (!strcmp(av[i], "-p") && i + 1 < ac) {
			pane = av[++i];
			continue;
		}
		if (n < 4)
			v[n++] = atoi(av[i]);
	}
	if (n < 2) {
		wb_err(HIBR_LERR, "usage: web draw tab row col [h w] [-p pane]");
		return 2;
	}
	if (!wb_dp)
		wb_dp = (const dp_api *)hibr_require(s, "display", DP_API_VER);
	if (!wb_dp || !wb_dp->isopen()) {
		wb_err(HIBR_LERR, "web draw: no display open");
		return HIBR_FAIL;
	}
	/* What a cell measures can change under a page with nothing told:
	   the first size came before the display was found, or a terminal
	   with another font attached. Asked here, where the display is in
	   hand; nothing changes, nothing is sent (Gitea #342). */
	if (t->rows > 0 && t->cols > 0)
		wb_size(t, t->rows, t->cols);
	if (v[2] < 0)
		v[2] = t->grows;
	if (v[3] < 0)
		v[3] = t->gcols;
	if (pane) {
		if (!wb_dp->prect || !wb_dp->prect(pane, &prow, &pcol, &ph, &pw)) {
			wb_err(HIBR_LERR, "web draw: no such pane: %s", pane);
			return HIBR_FAIL;
		}
		v[0] += prow;
		v[1] += pcol;
	} else {
		wb_dp->size(&ph, &pw);
	}
	return wb_draw(s, wb_dp, t, pane, v[0], v[1], v[2], v[3], prow, pcol, ph,
		       pw);
}

/* The usage line. */
void wb_usage(void)
{
	wb_err(HIBR_LERR, "usage: web open [url] | close|back|forward|reload|render|"
		      "url|title|text|links|loading|dirty|focus T | go T url | "
		      "wait T [ms] | size T rows cols | mode T cells|pixels|text | "
		      "set T js|images|dark on|off | set T zoom pct | set T ua text | "
		      "set T lang tags | set T dnt|notes on|off | "
		      "set T block patterns | set T geo 'lat lon' | "
		      "config browser|profile|args value | "
		      "clear cookies|cache|history [T...] | "
		      "permit geolocation|camera|microphone|notifications "
		      "allow|refuse | permit reset | downloads dir|off | "
		      "downloaded | notes | pdf T path | scroll T | "
		      "set T live on|off | set T render async|sync | send T js | evask T js | evget T id | "
		      "draw T row col [h w] "
		      "[-p pane] | click T row col | wheel T rows | key T name | "
		      "type T text | eval T js | tap|tapseek T | "
		      "sound T off|click|load | take T "
		      "[vfd|- [afd|-]] | caps | tabs | fd | poll | quit");
}

/* web: a browser, headless Chromium driven over its own pipe. */
int m_web(sh *s, int ac, char **av)
{
	const char *sub = ac > 1 ? av[1] : "";
	wb_tab *t;
	str o;
	size_t i;
	int r;

	wb_bury();
	if (ac < 2) {
		wb_usage();
		return 2;
	}
	if (!strcmp(sub, "open")) {
		t = wb_tabopen(ac > 2 ? av[2] : "");
		if (!t)
			return HIBR_FAIL;
		wb_sayn(s, t->id);
		return HIBR_OK;
	}
	if (!strcmp(sub, "tabs")) {
		s_init(&o);
		for (i = 0; i < wb.tabs.n; i++) {
			t = wb.tabs.p[i];
			if (!t)
				continue;
			if (o.n)
				s_ch(&o, ' ');
			s_num(&o, t->id);
		}
		wb_say(s, o.p ? o.p : "");
		s_free(&o);
		return HIBR_OK;
	}
	/* What this engine can do, for an app to ask before it asks for it: the
	 * WebKit module (hibr-browser) answers the same verb with its own list.
	 * config is a program and flags to start it with, tap a sound the app
	 * records and plays itself. */
	if (!strcmp(sub, "caps")) {
		wb_say(s, "js images zoom ua dark lang dnt block geo notes permit "
			  "downloads pdf live config tap renderasync send evask");
		return HIBR_OK;
	}
	if (!strcmp(sub, "fd")) {
		if (wb_start() != HIBR_OK)
			return HIBR_FAIL;
		wb_sayn(s, wb.out);
		return HIBR_OK;
	}
	if (!strcmp(sub, "poll")) {
		if (!wb_alive())
			return HIBR_FAIL;
		wb_events();
		for (i = 0; i < wb.tabs.n; i++) {
			t = wb.tabs.p[i];
			if (t && t->async)
				wb_aprog(t);
			if (t && (t->dirty || t->fresh))
				return HIBR_OK;
		}
		return HIBR_FAIL;
	}
	if (!strcmp(sub, "quit")) {
		wb_stop();
		return HIBR_OK;
	}
	if (!strcmp(sub, "config")) {
		if (ac < 3) {
			wb_usage();
			return 2;
		}
		return wb_config(av[2], ac > 3 ? av[3] : "");
	}
	if (!strcmp(sub, "clear"))
		return wb_clear(ac, av);
	if (!strcmp(sub, "permit")) {
		if (ac < 3) {
			wb_usage();
			return 2;
		}
		return wb_permit(av[2], ac > 3 ? av[3] : 0);
	}
	if (!strcmp(sub, "downloads")) {
		if (ac < 3) {
			wb_usage();
			return 2;
		}
		return wb_downloads(av[2]);
	}
	/* What has happened since the last asking, and forgotten once told:
	   status 1 when nothing has, so a poll costs nothing. */
	if (!strcmp(sub, "downloaded") || !strcmp(sub, "notes")) {
		vec *q = sub[0] == 'd' ? &wb.dlended : &wb.notes;

		if (wb_alive())
			wb_events();
		if (!q->n) {
			hibr_ret(s, "");
			return HIBR_FAIL;
		}
		wb_drain(s, q);
		return HIBR_OK;
	}
	if (ac < 3) {
		wb_usage();
		return 2;
	}
	t = wb_tabget(av[2]);
	if (!t)
		return HIBR_FAIL;
	if (!wb_alive()) {
		wb_err(HIBR_LERR, "web: the browser is not running");
		return HIBR_FAIL;
	}
	if (!strcmp(sub, "close")) {
		wb_tabclose(t);
		return HIBR_OK;
	}
	if (!strcmp(sub, "go")) {
		if (ac < 4) {
			wb_usage();
			return 2;
		}
		return wb_go(t, av[3]);
	}
	if (!strcmp(sub, "back"))
		return wb_hist(t, -1);
	if (!strcmp(sub, "forward"))
		return wb_hist(t, 1);
	if (!strcmp(sub, "reload"))
		return wb_hist(t, 0);
	if (!strcmp(sub, "wait"))
		return wb_wait(t, ac > 3 ? atol(av[3]) : 15000);
	if (!strcmp(sub, "size")) {
		if (ac < 5) {
			wb_usage();
			return 2;
		}
		return wb_size(t, atoi(av[3]), atoi(av[4]));
	}
	/* How a page is drawn: cells (text over the colours behind it) or
	   pixels (the page itself, no text layer). Changing it means the next
	   render takes a screenshot of the other size, so the page is marked
	   for one. */
	if (!strcmp(sub, "mode") && ac > 3) {
		int px = !strcmp(av[3], "pixels") || !strcmp(av[3], "sixel");

		if (!px && strcmp(av[3], "cells") && strcmp(av[3], "text")) {
			wb_err(HIBR_LERR, "web mode: cells or pixels, not %s", av[3]);
			return 2;
		}
		if (t->textonly != !strcmp(av[3], "text")) {
			t->textonly = !t->textonly;
			t->dirty = 1;
		}
		if (t->pixels != px) {
			t->pixels = px;
			free(t->shot);
			t->shot = 0;
			t->shotw = t->shoth = 0;
			t->dirty = 1;
			/* What a cell stands for goes with the mode, so the
			   page is laid out again at the same rows and cols. */
			if (t->rows > 0 && t->cols > 0)
				wb_size(t, t->rows, t->cols);
		}
		return HIBR_OK;
	}
	if (!strcmp(sub, "set")) {
		if (ac < 5) {
			wb_usage();
			return 2;
		}
		return wb_set(t, av[3], av[4]);
	}
	if (!strcmp(sub, "pdf")) {
		if (ac < 4) {
			wb_usage();
			return 2;
		}
		return wb_pdf(t, av[3]);
	}
	if (!strcmp(sub, "render")) {
		wb_events();
		t->hush = 1;
		r = wb_render(t);
		t->hush = 0;
		t->hushto = wb_ms() + 200;
		return r;
	}
	/* Where the page is scrolled to, how tall it is and how much shows,
	   in CSS pixels, from the last render: "top height shown". */
	if (!strcmp(sub, "scroll")) {
		s_init(&o);
		s_fmt(&o, "%ld %ld %ld", t->sy, t->sh, t->vh);
		wb_say(s, o.p);
		s_free(&o);
		return HIBR_OK;
	}
	if (!strcmp(sub, "draw"))
		return wb_drawcmd(s, t, ac, av);
	if (!strcmp(sub, "click")) {
		if (ac < 5) {
			wb_usage();
			return 2;
		}
		return wb_click(t, atoi(av[3]), atoi(av[4]));
	}
	if (!strcmp(sub, "wheel"))
		return wb_wheel(t, ac > 3 ? atoi(av[3]) : 3);
	if (!strcmp(sub, "key")) {
		if (ac < 4) {
			wb_usage();
			return 2;
		}
		return wb_key(t, av[3]);
	}
	if (!strcmp(sub, "type")) {
		if (ac < 4) {
			wb_usage();
			return 2;
		}
		return wb_type(t, av[3]);
	}
	if (!strcmp(sub, "eval")) {
		if (ac < 4) {
			wb_usage();
			return 2;
		}
		s_init(&o);
		r = wb_eval(t, av[3], &o);
		if (r == HIBR_OK)
			wb_say(s, o.p ? o.p : "");
		s_free(&o);
		return r;
	}
	/* A script whose answer nobody reads, sent and not waited for
	   (hibr-browser's NONBLOCKING step 2): play, pause, seek. */
	/* A script asked now and read on a later frame (cap evask), the shape
	   hibr-browser's webkit.so offers: evask says the id; evget is status
	   1 while the answer has not come, 0 with the value once it has, and
	   2 for a script the page refused, so "not yet" and "failed" differ. */
	if (!strcmp(sub, "evask")) {
		if (ac < 4) {
			wb_usage();
			return 2;
		}
		r = wb_evask(t, av[3]);
		if (!r)
			return HIBR_FAIL;
		wb_sayn(s, r);
		return HIBR_OK;
	}
	if (!strcmp(sub, "evget")) {
		if (ac < 4) {
			wb_usage();
			return 2;
		}
		s_init(&o);
		r = wb_evget(t, atoi(av[3]), &o);
		if (r == 0)
			wb_say(s, o.p ? o.p : "");
		s_free(&o);
		return r == 0 ? HIBR_OK : r == 1 ? HIBR_FAIL : 2;
	}
	if (!strcmp(sub, "send")) {
		if (ac < 4) {
			wb_usage();
			return 2;
		}
		return wb_evalsend(t, av[3]);
	}
	if (!strcmp(sub, "tap"))
		return wb_tap(t);
	if (!strcmp(sub, "tapseek"))
		return wb_tapseek(t);
	if (!strcmp(sub, "sound")) {
		if (ac < 4) {
			wb_usage();
			return 2;
		}
		return wb_sound(t, av[3]);
	}
	if (!strcmp(sub, "take"))
		return wb_take(s, t, ac > 3 && strcmp(av[3], "-") ? atoi(av[3]) : -1,
			       ac > 4 && strcmp(av[4], "-") ? atoi(av[4]) : -1);
	if (!strcmp(sub, "text"))
		return wb_text(s, t);
	if (!strcmp(sub, "links"))
		return wb_links(s, t);
	wb_events();
	if (!strcmp(sub, "url")) {
		wb_say(s, t->url.p ? t->url.p : "");
		return HIBR_OK;
	}
	if (!strcmp(sub, "title")) {
		s_init(&o);
		if (wb_eval(t, "document.title", &o) == HIBR_OK) {
			t->title.n = 0;
			s_cat(&t->title, o.p ? o.p : "");
		}
		s_free(&o);
		wb_say(s, t->title.p ? t->title.p : "");
		return HIBR_OK;
	}
	if (!strcmp(sub, "loading"))
		return wb_loading(t) ? HIBR_OK : HIBR_FAIL;
	if (!strcmp(sub, "dirty")) {
		if (t->async) {
			wb_events();
			wb_aprog(t);
		}
		return t->dirty || t->fresh ? HIBR_OK : HIBR_FAIL;
	}
	if (!strcmp(sub, "focus"))
		return t->focus ? HIBR_OK : HIBR_FAIL;
	wb_err(HIBR_LERR, "web: no subcommand %s", sub);
	return 2;
}

/* No browser yet: nothing open. */
int wb_ini(sh *s)
{
	(void)s;
	wb.in = wb.out = -1;
	wb.pid = 0;
	return HIBR_OK;
}

/* Stop the browser when the module goes. */
void wb_fini(sh *s)
{
	(void)s;
	wb_stop();
	wb_bury();
	wb_dp = 0;
}

const hibr_bi web_bi[] = {
	{ "web", m_web, "a browser: Chromium, headless, its pages drawn as cells" },
	HIBR_BI_END
};

HIBR_MODULE("web", "0.1", "a web browser: headless Chromium drawn as cells",
	    web_bi, wb_ini, wb_fini);
