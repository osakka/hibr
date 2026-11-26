/* A stand-in for hibr-ime's module, which the suites cannot depend on
   (Gitea #543), built by tests/screen.py and put first on the module path
   of a session that asks for it (screen.IME_STANDIN), so `need ime` finds
   it in the desktop's process and in every app's process alike, as it
   would find the real one. One method, "shout": its engine holds letters
   and commits them in angle brackets -- "sa" then a space is "<sa>" and the
   space. A word has three spellings to cycle through, <sa> [sa] {sa}, and
   a word taught reads as taught from then on, in every process (hibr-ime
   #1), kept in a file as the real module keeps the person's own layer.
   hibr-ime's own tests drive the real module. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include "hibr.h"

typedef struct ims_eng { char *w; int y, used; } ims_eng;

ims_eng *ims_e;
int ims_n;

/* Where taught words are kept: a line each, the word typed, a tab, what it
   reads as. */
char *ims_file(void)
{
	const char *d = getenv("XDG_DATA_HOME"), *h = getenv("HOME");
	char *p;

	if (!d || !*d)
		d = h && *h ? h : "/tmp";
	/* The folder may not have been made yet in a fresh session's home. */
	mkdir(d, 0700);
	p = malloc(strlen(d) + sizeof "/hibr-imestand.taught");
	strcpy(p, d);
	strcat(p, "/hibr-imestand.taught");
	return p;
}

/* What lat was taught to read as, newly allocated, or NULL. */
char *ims_taught(const char *lat)
{
	char *f = ims_file(), *l = 0, *got = 0, *t;
	size_t cap = 0, n = strlen(lat);
	FILE *fp = fopen(f, "r");
	ssize_t r;

	free(f);
	if (!fp)
		return 0;
	while ((r = getline(&l, &cap, fp)) > 0) {
		if (l[r - 1] == '\n')
			l[r - 1] = 0;
		t = strchr(l, '\t');
		if (t && (size_t)(t - l) == n && !strncmp(l, lat, n)) {
			free(got);
			got = strdup(t + 1);
		}
	}
	free(l);
	fclose(fp);
	return got;
}

/* A word as it shows in spelling y, newly allocated. */
char *ims_form(const char *w, int y)
{
	char *o, *t;
	size_t n = strlen(w);

	if (!n)
		return strdup("");
	if (y == 0 && (t = ims_taught(w)))
		return t;
	o = malloc(n + 3);
	o[0] = y == 1 ? '[' : y == 2 ? '{' : '<';
	memcpy(o + 1, w, n);
	o[n + 1] = y == 1 ? ']' : y == 2 ? '}' : '>';
	o[n + 2] = 0;
	return o;
}

/* Engine number a, or NULL. */
ims_eng *ims_get(const char *a)
{
	int i = atoi(a);

	return i >= 1 && i <= ims_n && ims_e[i - 1].used ? &ims_e[i - 1] : 0;
}

/* Answer one value, freeing it. */
int ims_ret1(sh *s, char *v)
{
	hibr_ret(s, v);
	free(v);
	return 0;
}

/* ime open|close|flush|feed|cycle|word|convert|preedit|teach ... */
int ims_ime(sh *s, int ac, char **av)
{
	ims_eng *e;
	char *v, *w, *c, *p, *k;
	char *three[3];
	size_t n;
	str nb = { 0, 0, 0 };

	if (ac < 2)
		return 2;
	if (!strcmp(av[1], "open")) {
		if (ac < 3 || strcmp(av[2], "shout")) {
			fprintf(stderr, "ime: no method %s\n", ac < 3 ? "" : av[2]);
			return 1;
		}
		ims_e = realloc(ims_e, (ims_n + 1) * sizeof *ims_e);
		memset(&ims_e[ims_n], 0, sizeof *ims_e);
		ims_e[ims_n].w = strdup("");
		ims_e[ims_n].used = 1;
		ims_n++;
		s_fmt(&nb, "%d", ims_n);
		hibr_ret(s, nb.p);
		s_free(&nb);
		return 0;
	}
	if (!strcmp(av[1], "convert"))
		return ac < 4 ? 2 : ims_ret1(s, ims_form(av[3], 0));
	if (!strcmp(av[1], "teach")) {
		FILE *fp;

		if (ac < 5 || strchr(av[4], ' ') || strchr(av[4], '\n') || strchr(av[3], '\t'))
			return 1;
		v = ims_file();
		fp = fopen(v, "a");
		free(v);
		if (!fp)
			return 1;
		fprintf(fp, "%s\t%s\n", av[3], av[4]);
		fclose(fp);
		return 0;
	}
	if (ac < 3 || !(e = ims_get(av[2])))
		return 1;
	if (!strcmp(av[1], "close")) {
		free(e->w);
		e->w = 0;
		e->used = 0;
		return 0;
	}
	if (!strcmp(av[1], "flush")) {
		v = ims_form(e->w, e->y);
		e->w[0] = 0;
		e->y = 0;
		return ims_ret1(s, v);
	}
	if (!strcmp(av[1], "word"))
		return ims_ret1(s, strdup(e->w));
	if (!strcmp(av[1], "preedit"))
		return ims_ret1(s, ims_form(e->w, e->y));
	if (!strcmp(av[1], "cycle")) {
		if (ac < 4)
			return 2;
		e->y = ((e->y + atoi(av[3])) % 3 + 3) % 3;
		three[0] = ims_form(e->w, e->y);
		hibr_retn(s, three, 1);
		free(three[0]);
		return 0;
	}
	if (!strcmp(av[1], "feed")) {
		if (ac < 4)
			return 2;
		k = av[3];
		c = strdup("");
		p = "0";
		n = strlen(e->w);
		if (k[0] >= 'a' && k[0] <= 'z' && !k[1]) {
			w = malloc(n + 2);
			memcpy(w, e->w, n);
			w[n] = k[0];
			w[n + 1] = 0;
			free(e->w);
			e->w = w;
			e->y = 0;
		} else if (!strcmp(k, "backspace")) {
			if (n) {
				e->w[n - 1] = 0;
				e->y = 0;
			} else {
				p = "1";
			}
		} else if (!strcmp(k, "escape")) {
			if (n)
				e->w[0] = 0;
			else
				p = "1";
		} else {
			free(c);
			c = ims_form(e->w, e->y);
			e->w[0] = 0;
			e->y = 0;
			p = "1";
		}
		three[0] = c;
		three[1] = p;
		three[2] = ims_form(e->w, e->y);
		hibr_retn(s, three, 3);
		free(c);
		free(three[2]);
		return 0;
	}
	return 2;
}

const hibr_bi ims_bi[] = { { "ime", ims_ime, "ime -- the suites' stand-in for hibr-ime" }, { 0, 0, 0 } };

HIBR_MODULE("ime", "1.0", "the suites' stand-in for hibr-ime's input methods", ims_bi, 0, 0);
