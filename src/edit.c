#include "pri.h"
#include "../mods/uni.h"
#include <sys/stat.h>
#include <ctype.h>
#include <dirent.h>
#include <errno.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <fcntl.h>
#include <signal.h>
#include <sys/ioctl.h>
#include <termios.h>
#include <pwd.h>
#include <unistd.h>

extern const hibr_bi bitab[];
extern volatile sig_atomic_t g_int, g_hup;

sh *ed_sh;
struct termios ed_saved;
int ed_raw;

typedef struct est est;
struct est { const char *ps; char *rps; int orows, orow; };


/* Report the byte length announced by a UTF-8 lead byte. */
int u8len(unsigned char c)
{
	if (c < 0x80)
		return 1;
	if ((c & 0xE0) == 0xC0)
		return 2;
	if ((c & 0xF0) == 0xE0)
		return 3;
	if ((c & 0xF8) == 0xF0)
		return 4;
	return 1;
}

/* Decode one UTF-8 character, returning the bytes consumed; what only looks
   like one -- an overlong form, a surrogate, past U+10FFFF -- is its first
   byte alone, as any byte that begins no character is. */
int u8dec(const char *p, size_t n, unsigned *cp)
{
	unsigned char c = (unsigned char)p[0];
	int l = u8len(c), i;

	if (l == 1 || (size_t)l > n) {
		*cp = c;
		return 1;
	}
	*cp = c & (unsigned)(0xFF >> (l + 1));
	for (i = 1; i < l; i++) {
		if (((unsigned char)p[i] & 0xC0) != 0x80) {
			*cp = c;
			return 1;
		}
		*cp = (*cp << 6) | ((unsigned char)p[i] & 0x3F);
	}
	if (*cp < (l == 2 ? 0x80u : l == 3 ? 0x800u : 0x10000u) || *cp > 0x10FFFF ||
	    (*cp >= 0xD800 && *cp <= 0xDFFF)) {
		*cp = c;
		return 1;
	}
	return l;
}


/* Report how many terminal columns a codepoint occupies. */
int u8w(unsigned c)
{
	size_t lo = 0, hi = u8wtab_n, mid;

	if (c < 32 || (c >= 0x7F && c < 0xA0))
		return 0;

	if (c < 0x0300)
		return 1;
	while (lo < hi) {
		mid = (lo + hi) / 2;
		if (c < u8wtab[mid].lo)
			hi = mid;
		else if (c > u8wtab[mid].hi)
			lo = mid + 1;
		else
			return u8wtab[mid].w;
	}
	return 1;
}

/* Step back one character, taking any combining marks with it. */
size_t u8prev(str *b, size_t pos)
{
	unsigned cp;
	size_t q;

	while (pos) {
		q = pos - 1;
		while (q && ((unsigned char)b->p[q] & 0xC0) == 0x80)
			q--;
		u8dec(b->p + q, pos - q, &cp);
		pos = q;
		if (u8w(cp))
			break;
	}
	return pos;
}

/* Step forward one character, taking any combining marks with it. */
size_t u8next(str *b, size_t pos)
{
	unsigned cp;
	int l;

	if (pos >= b->n)
		return b->n;
	pos += (size_t)u8dec(b->p + pos, b->n - pos, &cp);
	while (pos < b->n) {
		l = u8dec(b->p + pos, b->n - pos, &cp);
		if (u8w(cp))
			break;
		pos += (size_t)l;
	}
	return pos;
}

/* Put the terminal into character at a time mode. */
int ed_on(void)
{
	struct termios t;

	if (tcgetattr(0, &ed_saved) < 0)
		return HIBR_FAIL;
	t = ed_saved;
	t.c_lflag &= ~(unsigned)(ICANON | ECHO | IEXTEN);
	t.c_iflag &= ~(unsigned)(IXON | ICRNL);
	t.c_cc[VMIN] = 1;
	t.c_cc[VTIME] = 0;
	if (tcsetattr(0, TCSADRAIN, &t) < 0)
		return HIBR_FAIL;
	ed_raw = 1;
	return HIBR_OK;
}

/* Restore the terminal settings. */
void ed_off(void)
{
	if (ed_raw)
		tcsetattr(0, TCSADRAIN, &ed_saved);
	ed_raw = 0;
}

/* Write a buffer straight to the terminal. */
void ed_put(const char *p, size_t n)
{
	while (n) {
		ssize_t w = write(2, p, n);
		if (w <= 0)
			return;
		p += w;
		n -= (size_t)w;
	}
}

/* Report the terminal width, falling back to eighty columns. */
int ed_cols(void)
{
	struct winsize w;

	if (ioctl(2, TIOCGWINSZ, &w) == 0 && w.ws_col > 0)
		return (int)w.ws_col;
	return 80;
}

/* Skip one escape sequence in a prompt, from its ESC: a CSI to its final
   byte, an OSC or other string to BEL or ESC \\ -- a window title set in
   PS1 is one -- and anything else as ESC and one byte. Shared by ed_pos and
   ed_width, which counted an OSC's text as columns (Gitea #469). */
const char *ed_esc(const char *p)
{
	p++;
	if (*p == '[') {
		p++;
		while (*p && !(*p >= '@' && *p <= '~'))
			p++;
		return *p ? p + 1 : p;
	}
	if (*p == ']' || *p == 'P' || *p == '_' || *p == '^' || *p == 'X') {
		for (p++; *p; p++) {
			if (*p == 7)
				return p + 1;
			if (*p == 27 && p[1] == '\\')
				return p + 2;
		}
		return p;
	}
	return *p ? p + 1 : p;
}

/* Lay the prompt and buffer out in rows, reporting the cursor cell. */
void ed_pos(const char *ps, str *b, size_t pos, int cols, int *rows, int *crow,
	    int *ccol, int *ecol)
{
	const char *p = ps;
	size_t i = 0, pn = strlen(ps);
	unsigned cp;
	int row = 0, col = 0, w, l;

	while (*p) {
		if (*p == 27) {
			p = ed_esc(p);
			continue;
		}
		if (*p == '\n') {
			row++;
			col = 0;
			p++;
			continue;
		}
		l = u8dec(p, pn - (size_t)(p - ps), &cp);
		w = u8w(cp);
		if (col + w > cols) {
			row++;
			col = 0;
		}
		col += w;
		p += l;
	}
	*crow = row;
	*ccol = col;
	while (i < b->n) {
		l = u8dec(b->p + i, b->n - i, &cp);
		w = u8w(cp);
		if (col + w > cols) {
			row++;
			col = 0;
		}
		if (i == pos) {
			*crow = row;
			*ccol = col;
		}
		col += w;
		i += (size_t)l;
	}
	if (pos >= b->n) {
		*crow = row;
		*ccol = col;
	}
	*rows = row + 1;
	*ecol = col;
}

/* Display width of a prompt, counting no escape sequence and no zero width. */
int ed_width(const char *p)
{
	const char *b = p;
	size_t n = strlen(p);
	unsigned cp;
	int col = 0, l;

	while (*p) {
		if (*p == 27) {
			p = ed_esc(p);
			continue;
		}
		l = u8dec(p, n - (size_t)(p - b), &cp);
		col += u8w(cp);
		p += l;
	}
	return col;
}

/* The right prompt the prompt hook handed over for the next line, as final
   text in place of RPS1; ed_line takes it, so it lasts one line. */
char *ed_rtext;

/* Expand one of the optional prompts, or give null when it is not set. */
char *ed_prompt(sh *s, const char *nm)
{
	const char *v = hibr_get(s, nm);

	return v && *v ? pr_make(s, v) : 0;
}

/* Whether a text may hold right-to-left, by its lead bytes alone; box drawing never does. */
int u8rtlq(const char *t, size_t n)
{
	const unsigned char *p = (const unsigned char *)t, *e = p + n;

	for (; p < e; p++) {
		if (*p < 0xD6)
			continue;
		if (*p <= 0xDF || (*p == 0xE0 && p + 1 < e && p[1] >= 0xA0 && p[1] <= 0xA3))
			return 1;
		if (p + 2 < e && *p == 0xE2 && p[1] == 0x80 &&
		    (p[2] == 0x8F || (p[2] >= 0xAA && p[2] <= 0xAE)))
			return 1;
		if (p + 2 < e && *p == 0xE2 && p[1] == 0x81 && p[2] >= 0xA6 && p[2] <= 0xA9)
			return 1;
		if (p + 1 < e && *p == 0xEF && p[1] >= 0xAC && p[1] <= 0xBB)
			return 1;
		if (p + 2 < e && *p == 0xF0 && ((p[1] == 0x90 && p[2] >= 0xA0) || p[1] == 0x9E))
			return 1;
	}
	return 0;
}

/* The uni module when the line holds right-to-left text and HIBR_BIDI is not off. */
const uni_api *ed_uni(str *b)
{
	const char *v;
	const uni_api *u;

	if (!ed_sh || !b->n || !u8rtlq(b->p, b->n))
		return 0;
	v = hibr_get(ed_sh, "HIBR_BIDI");
	if (v && !strcmp(v, "off"))
		return 0;
	u = hibr_require(ed_sh, "uni", UNI_VER);
	return u && u->rtl(b->p, b->n) ? u : 0;
}

/* Repaint a right-to-left line: rows cut in logical order, each drawn in display order. */
void ed_drawbi(est *e, str *b, size_t pos, const uni_api *u)
{
	int cols = ed_cols(), rows = 1, crow = 0, ccol = 0, prow, pcol, pe, col, c0, w, l, k, *map;
	str o, vis, empty;
	size_t i = 0, start, nc, ci, cpa = 0;
	unsigned cp;

	s_init(&empty);
	ed_pos(e->ps, &empty, 0, cols, &rows, &prow, &pcol, &pe);
	s_init(&o);
	s_init(&vis);
	if (e->orows - 1 - e->orow > 0) {
		s_cat(&o, "\033[");
		s_num(&o, e->orows - 1 - e->orow);
		s_ch(&o, 'B');
	}
	for (k = 0; k < e->orows - 1; k++)
		s_cat(&o, "\r\033[0K\033[1A");
	s_cat(&o, "\r\033[0K");
	s_cat(&o, e->ps);
	rows = prow + 1;
	crow = prow;
	ccol = pcol;
	col = pcol;
	while (i < b->n) {
		start = i;
		nc = 0;
		ci = (size_t)-1;
		c0 = col;
		while (i < b->n) {
			l = u8dec(b->p + i, b->n - i, &cp);
			w = u8w(cp);
			if (col + w > cols && i > start)
				break;
			if (i == pos)
				ci = nc;
			col += w;
			i += (size_t)l;
			nc++;
		}
		map = xm(sizeof *map * (nc + 1));
		u->vismap(b->p, b->n, cpa, cpa + nc, 2, &vis, map);
		cpa += nc;
		s_add(&o, vis.p ? vis.p : "", vis.n);
		if (ci != (size_t)-1 || (pos >= b->n && i >= b->n)) {
			crow = rows - 1;
			ccol = c0 + map[ci != (size_t)-1 ? ci : nc];
		}
		free(map);
		if (i < b->n) {
			s_cat(&o, "\r\n\033[0K");
			rows++;
			col = 0;
		}
	}
	if (pos >= b->n && ccol >= cols) {
		s_cat(&o, "\r\n");
		rows++;
		crow = rows - 1;
		ccol = 0;
	}
	if (rows - 1 - crow > 0) {
		s_cat(&o, "\033[");
		s_num(&o, rows - 1 - crow);
		s_ch(&o, 'A');
	}
	s_ch(&o, '\r');
	if (ccol) {
		s_cat(&o, "\033[");
		s_num(&o, ccol);
		s_ch(&o, 'C');
	}
	ed_put(o.p, o.n);
	s_free(&o);
	s_free(&vis);
	e->orows = rows;
	e->orow = crow;
	lg(HIBR_LTRC, "draw bidi %d rows, cursor row %d col %d", rows, crow, ccol);
}

/* Repaint a line that may wrap over several rows, then place the cursor. */
void ed_draw(est *e, str *b, size_t pos)
{
	int cols = ed_cols();
	str o;
	int rows, crow, ccol, ecol, i, prows = 0;
	const uni_api *u = ed_uni(b);

	if (u) {
		ed_drawbi(e, b, pos, u);
		return;
	}
	ed_pos(e->ps, b, pos, cols, &rows, &crow, &ccol, &ecol);
	if (e->rps) {
		str z;
		int zr, zc;
		s_init(&z);
		ed_pos(e->ps, &z, 0, cols, &prows, &zr, &zc, &zc);
	}
	s_init(&o);
	if (e->orows - 1 - e->orow > 0) {
		s_cat(&o, "\033[");
		s_num(&o, e->orows - 1 - e->orow);
		s_ch(&o, 'B');
	}
	for (i = 0; i < e->orows - 1; i++)
		s_cat(&o, "\r\033[0K\033[1A");
	s_cat(&o, "\r\033[0K");
	s_cat(&o, e->ps);
	s_add(&o, b->p ? b->p : "", b->n);
	if (e->rps && rows == prows) {
		int rw = ed_width(e->rps);
		if (rw && ecol + rw + 1 < cols) {
			s_cat(&o, "\033[");
			s_num(&o, cols - rw);
			s_ch(&o, 'G');
			s_cat(&o, e->rps);
		}
	}
	if (pos >= b->n && ecol >= cols) {
		s_cat(&o, "\n\r");
		rows++;
		crow = rows - 1;
		ccol = 0;
	}
	if (rows - 1 - crow > 0) {
		s_cat(&o, "\033[");
		s_num(&o, rows - 1 - crow);
		s_ch(&o, 'A');
	}
	s_ch(&o, '\r');
	if (ccol) {
		s_cat(&o, "\033[");
		s_num(&o, ccol);
		s_ch(&o, 'C');
	}
	ed_put(o.p, o.n);
	s_free(&o);
	e->orows = rows;
	e->orow = crow;
	lg(HIBR_LTRC, "draw %d rows, cursor row %d col %d", rows, crow, ccol);
}

/* Forget the painted layout because the cursor moved to a fresh line. */
void ed_fresh(est *e)
{
	e->orows = 1;
	e->orow = 0;
}

/* Replace the edit buffer with a history entry. */
void ed_load(str *b, size_t *pos, const char *t)
{
	b->n = 0;
	if (b->p)
		b->p[0] = 0;
	s_cat(b, t ? t : "");
	*pos = b->n;
}

/* How many command lines this shell has been given, for a prompt's \#:
   counted where one is entered, so loading the history file adds none. */
long hs_count;

/* Append a line to the history, skipping blanks and repeats. */
void hs_add(sh *s, const char *line)
{
	const char *p = line;
	size_t i;

	while (*p == ' ' || *p == '\t')
		p++;
	if (!*p || *p == '\n')
		return;
	if (s->hist.n && !strcmp((char *)s->hist.p[s->hist.n - 1], line))
		return;
	v_add(&s->hist, xs(line));
	if (s->hist.n > HIBR_HIST) {
		free(s->hist.p[0]);
		for (i = 1; i < s->hist.n; i++)
			s->hist.p[i - 1] = s->hist.p[i];
		s->hist.n--;
	}
}

/* Work out where the history file lives. */
char *hs_path(sh *s)
{
	const char *h = hibr_get(s, "HIBR_HISTFILE");
	const char *home;
	str b;

	if (h && *h)
		return xs(h);
	home = hibr_get(s, "HOME");
	if (!home || !*home)
		return 0;
	s_init(&b);
	s_cat(&b, home);
	s_cat(&b, "/.hibr_history");
	return b.p;
}

/* Load the saved history. */
int ed_init(sh *s)
{
	FILE *f;
	char *line;

	s->hfile = hs_path(s);
	if (!s->hfile)
		return HIBR_OK;
	f = fopen(s->hfile, "r");
	if (!f) {
		lg(HIBR_LDBG, "no history at %s", s->hfile);
		return HIBR_OK;
	}
	while ((line = rdline(f))) {
		size_t n = strlen(line);
		if (n && line[n - 1] == '\n')
			line[n - 1] = 0;
		hs_add(s, line);
		free(line);
	}
	fclose(f);
	lg(HIBR_LDBG, "loaded %lu history lines", (unsigned long)s->hist.n);
	return HIBR_OK;
}

/* Save the history and drop it. */
void ed_fini(sh *s)
{
	FILE *f;
	size_t i;

	ed_off();
	if (s->hfile && s->hist.n) {
		str tmp;
		int fd;
		char *dst = realpath(s->hfile, 0);

		if (!dst)
			dst = xs(s->hfile);
		else if (strcmp(dst, s->hfile))
			lg(HIBR_LDBG, "history file is a link: writing %s", dst);
		s_init(&tmp);
		s_fmt(&tmp, "%s.%ld.tmp", dst, (long)getpid());
		fd = open(tmp.p, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
		f = fd >= 0 ? fdopen(fd, "w") : 0;
		if (f) {
			for (i = 0; i < s->hist.n; i++)
				fprintf(f, "%s\n", (char *)s->hist.p[i]);
			if (fclose(f) || rename(tmp.p, dst)) {
				lg(HIBR_LWRN, "cannot write %s: %s", s->hfile,
				   strerror(errno));
				unlink(tmp.p);
			} else {
				lg(HIBR_LDBG, "history written whole, readable by its owner alone");
			}
		} else {
			if (fd >= 0)
				close(fd);
			lg(HIBR_LWRN, "cannot write %s: %s", s->hfile,
			   strerror(errno));
		}
		s_free(&tmp);
		free(dst);
	}
	for (i = 0; i < s->hist.n; i++)
		free(s->hist.p[i]);
	v_free(&s->hist);
	free(s->hfile);
	s->hfile = 0;
}

/* Add a candidate if it carries the prefix. */
void ed_cand1(vec *out, const char *nm, const char *pre, size_t pn)
{
	size_t i;

	if (strncmp(nm, pre, pn))
		return;
	for (i = 0; i < out->n; i++)
		if (!strcmp((char *)out->p[i], nm))
			return;
	v_add(out, xs(nm));
}

/* Collect executables on PATH that carry the prefix. */
void ed_path(sh *s, const char *pre, size_t pn, vec *out)
{
	const char *p = hibr_get(s, "PATH");
	const char *q;
	DIR *d;
	struct dirent *de;
	str dir, full;
	struct stat st;

	if (!p)
		return;
	while (*p) {
		size_t n;
		q = strchr(p, ':');
		n = q ? (size_t)(q - p) : strlen(p);
		s_init(&dir);
		s_add(&dir, n ? p : ".", n ? n : 1);
		d = opendir(dir.p);
		if (d) {
			while ((de = readdir(d))) {
				if (strncmp(de->d_name, pre, pn))
					continue;
				if (de->d_name[0] == '.')
					continue;
				s_init(&full);
				s_add(&full, dir.p, dir.n);
				s_ch(&full, '/');
				s_cat(&full, de->d_name);
				if (!stat(full.p, &st) && (st.st_mode & 0111))
					ed_cand1(out, de->d_name, pre, pn);
				s_free(&full);
			}
			closedir(d);
		}
		s_free(&dir);
		if (!q)
			break;
		p = q + 1;
	}
}

/* Ask a user supplied function for candidates. */
int ed_hook(sh *s, const char *cmd, const char *word, vec *out)
{
	const char *word0 = word;
	char *key = (char *)cmd;
	const char *fn = v_getp(s, "COMPLETE", &key, 1);
	struct hksave hs;
	str c;
	vec *res;
	size_t i;

	if (!fn || !*fn || !fn_find(s, fn))
		return 0;
	s_init(&c);
	s_cat(&c, fn);
	s_cat(&c, " '");
	s_cat(&c, cmd);
	s_cat(&c, "' ");
	s_sq(&c, word);
	hk_save(s, &hs);
	ed_off();
	lg(HIBR_LTRC, "completion hook runs with the shell's state kept, out of raw mode");
	hibr_run(s, c.p);
	ed_on();
	hk_restore(s, &hs);
	s_free(&c);
	res = vb_get(s);
	v_list(s, "RET", 0, 0, res, 0);
	for (i = 0; i < res->n; i++)
		if (*(char *)res->p[i])
			ed_cand1(out, (char *)res->p[i], word0, strlen(word0));
	vb_put(s, res);
	lg(HIBR_LTRC, "completion hook %s gave %lu", fn, (unsigned long)out->n);
	return 1;
}

/* How long the $ or ${ before a partial variable name is, or 0 when the word is not one. */
int ed_isvar(const char *w)
{
	int k = w[0] == '$' ? w[1] == '{' ? 2 : 1 : 0;
	const char *p;

	if (!k)
		return 0;
	for (p = w + k; *p; p++)
		if (!(isalnum((unsigned char)*p) || *p == '_'))
			return 0;
	return k;
}

/* Collect completion candidates for a partial word. */
void ed_cand(sh *s, str *b, size_t start, const char *word, vec *out, str *dir)
{
	const char *sl = strrchr(word, '/');
	const char *base = sl ? sl + 1 : word;
	size_t bn = strlen(base), i;
	const hibr_bi *bi;
	DIR *d;
	struct dirent *de;
	str full, cmd;
	node *f;
	var *v;
	int iscmd = 1;
	size_t seg = 0;

	s_init(dir);
	for (i = 0; i < start; i++)
		if (strchr(";|&(\n", b->p[i]))
			seg = i + 1;
	for (i = seg; i < start; i++)
		if (b->p[i] != ' ' && b->p[i] != '\t')
			iscmd = 0;
	if ((i = (size_t)ed_isvar(word))) {
		size_t pk = i;
		for (i = 0; i < s->tsz; i++)
			for (v = s->tab[i]; v; v = v->nx) {
				if (!isname(v->k))
					continue;
				s_init(&full);
				s_add(&full, word, pk);
				s_cat(&full, v->k);
				ed_cand1(out, full.p, word, strlen(word));
				s_free(&full);
			}
		return;
	}
	if (!iscmd) {
		size_t cs = seg, ce;
		while (cs < b->n && (b->p[cs] == ' ' || b->p[cs] == '\t'))
			cs++;
		ce = cs;
		while (ce < b->n && b->p[ce] != ' ' && b->p[ce] != '\t')
			ce++;
		s_init(&cmd);
		s_add(&cmd, b->p + cs, ce - cs);
		if (cmd.n && ed_hook(s, cmd.p, word, out)) {
			s_free(&cmd);
			return;
		}
		s_free(&cmd);
	}
	if (iscmd && !sl) {
		for (bi = bitab; bi->nm; bi++)
			ed_cand1(out, bi->nm, base, bn);
		for (i = 0; i < s->fns.n; i++) {
			f = (node *)s->fns.p[i];
			ed_cand1(out, f->s, base, bn);
		}
		ed_path(s, base, bn, out);
	}
	if (sl)
		s_add(dir, word, (size_t)(sl - word + 1));
	d = opendir(dir->n ? dir->p : ".");
	if (!d) {
		lg(HIBR_LTRC, "completion: cannot read %s", dir->n ? dir->p : ".");
		return;
	}
	while ((de = readdir(d))) {
		struct stat st;
		if (strncmp(de->d_name, base, bn))
			continue;
		if (de->d_name[0] == '.' && base[0] != '.')
			continue;
		if (!strcmp(de->d_name, ".") || !strcmp(de->d_name, ".."))
			continue;
		s_init(&full);
		s_add(&full, dir->p ? dir->p : "", dir->n);
		s_cat(&full, de->d_name);
		{
			int isd = !stat(full.p, &st) && S_ISDIR(st.st_mode);
			s_free(&full);
			s_init(&full);
			s_cat(&full, de->d_name);
			if (isd)
				s_ch(&full, '/');
		}
		ed_cand1(out, full.p, base, bn);
		s_free(&full);
	}
	closedir(d);
}

/* Order completion candidates. */
int edcmp(const void *a, const void *b)
{
	return strcmp(*(char *const *)a, *(char *const *)b);
}

/* Where the word under the cursor starts, reading the line from its start
   as the shell would: a blank or one of ;|&<>() ends a word only when it is
   neither quoted nor escaped, so `My\ Fo` and `"My Fo` are each one word.
   *q is the quote the cursor is inside, or 0 (Gitea #350). */
size_t ed_wstart(const char *b, size_t pos, int *q)
{
	size_t i, ws = 0;
	int in = 0;

	for (i = 0; i < pos; i++) {
		char c = b[i];

		if (in == '\'') {
			if (c == '\'')
				in = 0;
			continue;
		}
		if (c == '\\' && i + 1 < pos) {
			i++;
			continue;
		}
		if (in == '"') {
			if (c == '"')
				in = 0;
			continue;
		}
		if (c == '\'' || c == '"') {
			in = c;
			continue;
		}
		if (strchr(" \t;|&<>()", c))
			ws = i + 1;
	}
	*q = in;
	return ws;
}

/* What a typed word means: its quotes taken off and its backslashes undone,
   the way the shell would read it. */
void ed_dequote(const char *t, size_t n, str *o)
{
	size_t i;
	int in = 0;

	for (i = 0; i < n; i++) {
		char c = t[i];

		if (in == '\'') {
			if (c == '\'')
				in = 0;
			else
				s_ch(o, c);
			continue;
		}
		if (in == '"') {
			if (c == '"')
				in = 0;
			else if (c == '\\' && i + 1 < n && strchr("$`\"\\", t[i + 1]))
				s_ch(o, t[++i]);
			else
				s_ch(o, c);
			continue;
		}
		if (c == '\\' && i + 1 < n) {
			s_ch(o, t[++i]);
			continue;
		}
		if (c == '\'' || c == '"') {
			in = c;
			continue;
		}
		s_ch(o, c);
	}
}

/* A leading ~ or ~user turned into its home, for looking the word up; the
   line keeps what was typed. */
void ed_tilde(str *w)
{
	size_t e;
	const char *h = 0;
	struct passwd *pw;
	str o, u;

	if (!w->n || w->p[0] != '~')
		return;
	for (e = 1; e < w->n && w->p[e] != '/'; e++)
		;
	if (e == 1) {
		h = getenv("HOME");
	} else {
		s_init(&u);
		s_add(&u, w->p + 1, e - 1);
		pw = getpwnam(u.p);
		s_free(&u);
		h = pw ? pw->pw_dir : 0;
	}
	if (!h)
		return;
	s_init(&o);
	s_cat(&o, h);
	s_add(&o, w->p + e, w->n - e);
	w->n = 0;
	s_add(w, o.p, o.n);
	s_free(&o);
}

/* A completed name, quoted for where it goes: inside '...' only a quote
   matters, inside "..." $ ` " and \ do, and outside any quote every
   character the shell gives a meaning is escaped -- a space above all,
   which is what made `cd My<Tab>` give a cd two words. */
void ed_quote(str *o, const char *t, size_t n, int q)
{
	size_t i;

	for (i = 0; i < n; i++) {
		char c = t[i];

		if (q == '\'') {
			if (c == '\'')
				s_cat(o, "'\\''");
			else
				s_ch(o, c);
		} else if (q == '"') {
			if (strchr("$`\"\\", c))
				s_ch(o, '\\');
			s_ch(o, c);
		} else {
			if (strchr(" \t\n\\'\"`$&;|<>()*?[]{}!#", c) ||
			    (c == '~' && i == 0 && !o->n))
				s_ch(o, '\\');
			s_ch(o, c);
		}
	}
}

/* Extend the word under the cursor from the filesystem and builtins. The
   word is read as the shell reads it and what it gains is written as the
   shell would need it, in the word's own quoting (Gitea #350). */
void ed_tab(sh *s, est *e, str *b, size_t *pos)
{
	size_t st, i, k, keep = 0;
	vec c = { 0, 0, 0 };
	str dir, word, common, raw;
	int q, qq, var;

	st = ed_wstart(b->p ? b->p : "", *pos, &q);
	s_init(&word);
	s_add(&word, b->p + st, *pos - st);
	s_init(&raw);
	ed_dequote(word.p ? word.p : "", word.n, &raw);
	if (!raw.p)
		s_cat(&raw, "");
	ed_tilde(&raw);
	var = ed_isvar(raw.p ? raw.p : "");
	ed_cand(s, b, st, raw.p ? raw.p : "", &c, &dir);
	if (!c.n) {
		s_free(&word);
		s_free(&raw);
		s_free(&dir);
		return;
	}
	if (c.n > 1)
		qsort(c.p, c.n, sizeof *c.p, edcmp);
	s_init(&common);
	s_cat(&common, (char *)c.p[0]);
	for (i = 1; i < c.n; i++) {
		char *o = (char *)c.p[i];
		for (k = 0; k < common.n && o[k] && o[k] == common.p[k]; k++)
			;
		common.n = k;
		common.p[k] = 0;
	}
	if (c.n > 1) {
		const char *f0 = (char *)c.p[0];

		k = common.n;
		while (k && ((unsigned char)f0[k] & 0xc0) == 0x80)
			k--;
		if (k < common.n) {
			lg(HIBR_LTRC, "completion: the common part stops before a character it would cut");
			common.n = k;
			common.p[k] = 0;
		}
	}
	if (c.n > 1) {
		str o;
		s_init(&o);
		s_cat(&o, "\r\n");
		for (i = 0; i < c.n; i++) {
			s_cat(&o, (char *)c.p[i]);
			s_ch(&o, ' ');
		}
		s_cat(&o, "\r\n");
		ed_put(o.p, o.n);
		s_free(&o);
		ed_fresh(e);
	}
	/* What was typed up to the last /, kept as it was typed -- its own
	   quotes and escapes, a ~ unexpanded -- and the completed name after
	   it, quoted for where the cursor is. */
	for (i = 0; i < word.n; i++)
		if (word.p[i] == '/')
			keep = i + 1;
	{
		str nb;
		int whole = c.n == 1 && common.n &&
			    common.p[common.n - 1] != '/';

		s_init(&nb);
		s_add(&nb, b->p, st);
		s_add(&nb, word.p ? word.p : "", keep);
		/* The quote open after what is kept decides how the name is
		   written, and a single match that is not a folder closes it
		   before its space, as bash does. What was typed of the name
		   itself is replaced by the name, so a word half in one quoting
		   and half in another comes out in one. */
		qq = 0;
		ed_wstart(word.p ? word.p : "", keep, &qq);
		if (!qq && keep < word.n &&
		    (word.p[keep] == '\'' || word.p[keep] == '"')) {
			qq = word.p[keep];
			s_ch(&nb, (char)qq);
		}
		if (var)
			s_add(&nb, common.p ? common.p : "", common.n);
		else
			ed_quote(&nb, common.p ? common.p : "", common.n, qq);
		if (whole && var == 2)
			s_ch(&nb, '}');
		if (whole && qq)
			s_ch(&nb, (char)qq);
		if (whole)
			s_ch(&nb, ' ');
		k = nb.n;
		s_add(&nb, b->p + *pos, b->n - *pos);
		b->n = 0;
		if (b->p)
			b->p[0] = 0;
		s_add(b, nb.p ? nb.p : "", nb.n);
		*pos = k;
		s_free(&nb);
	}
	for (i = 0; i < c.n; i++)
		free(c.p[i]);
	v_free(&c);
	s_free(&common);
	s_free(&word);
	s_free(&raw);
	s_free(&dir);
	ed_draw(e, b, *pos);
}

/* Delete the word before the cursor. */
void ed_killw(str *b, size_t *pos)
{
	size_t e = *pos;

	while (*pos && (b->p[*pos - 1] == ' ' || b->p[*pos - 1] == '\t'))
		(*pos)--;
	while (*pos && b->p[*pos - 1] != ' ' && b->p[*pos - 1] != '\t')
		(*pos)--;
	memmove(b->p + *pos, b->p + e, b->n - e);
	b->n -= e - *pos;
	b->p[b->n] = 0;
}

/* Whether a byte belongs to a word for moving by words: a letter, a digit, or part of a UTF-8 character. */
int ed_wch(char c)
{
	return isalnum((unsigned char)c) || (unsigned char)c >= 0x80;
}

/* Where moving one word left from pos lands: the start of the word before it. */
size_t ed_wordl(str *b, size_t pos)
{
	while (pos && !ed_wch(b->p[pos - 1]))
		pos--;
	while (pos && ed_wch(b->p[pos - 1]))
		pos--;
	return pos;
}

/* Where moving one word right from pos lands: the end of the word after it. */
size_t ed_wordr(str *b, size_t pos)
{
	while (pos < b->n && !ed_wch(b->p[pos]))
		pos++;
	while (pos < b->n && ed_wch(b->p[pos]))
		pos++;
	return pos;
}

/* Remove the bytes from a to e of the line. */
void ed_cut(str *b, size_t a, size_t e)
{
	if (e <= a)
		return;
	memmove(b->p + a, b->p + e, b->n - e);
	b->n -= e - a;
	b->p[b->n] = 0;
}

/* Act on a finished ESC [ or ESC O sequence, alt or ctrl moving by words; 1 for an up or down arrow, left to the caller. */
int ed_csi(str *b, size_t *pos, int intro, const char *seq, char fin, int meta)
{
	const char *sc = strchr(seq, ';');
	int n1 = atoi(seq), md = sc ? atoi(sc + 1) : 1;
	int word = meta || (md > 1 && ((md - 1) & 6)) || (!sc && n1 == 5);

	if (intro == 'O' && (fin == 'c' || fin == 'd')) {
		word = 1;
		fin = fin == 'c' ? 'C' : 'D';
	}
	switch (fin) {
	case 'A':
	case 'B':
		return 1;
	case 'C':
		*pos = word ? ed_wordr(b, *pos) : *pos < b->n ? u8next(b, *pos) : *pos;
		break;
	case 'D':
		*pos = word ? ed_wordl(b, *pos) : *pos ? u8prev(b, *pos) : 0;
		break;
	case 'H':
		*pos = 0;
		break;
	case 'F':
		*pos = b->n;
		break;
	case '~':
		if (n1 == 1 || n1 == 7)
			*pos = 0;
		else if (n1 == 4 || n1 == 8)
			*pos = b->n;
		else if (n1 == 3 && word)
			ed_cut(b, *pos, ed_wordr(b, *pos));
		else if (n1 == 3 && *pos < b->n)
			ed_cut(b, *pos, u8next(b, *pos));
		break;
	default:
		lg(HIBR_LTRC, "line editor: escape sequence %s%c ignored", seq, fin);
	}
	return 0;
}

/* Incremental reverse search through the history. */
int ed_search(sh *s, str *b, size_t *pos)
{
	str q, line;
	size_t hi = s->hist.n;
	size_t found = s->hist.n;
	char c;
	int rc = 0;

	s_init(&q);
	s_init(&line);
	for (;;) {
		size_t i;
		int hit = 0;
		for (i = hi; i-- > 0;) {
			if (!q.n || strstr((char *)s->hist.p[i], q.p)) {
				found = i;
				hit = 1;
				break;
			}
		}
		line.n = 0;
		s_cat(&line, "\r\033[K(reverse-i-search)`");
		s_add(&line, q.p ? q.p : "", q.n);
		s_cat(&line, hit ? "': " : "' (failed): ");
		if (hit)
			s_cat(&line, (char *)s->hist.p[found]);
		ed_put(line.p, line.n);
		if (read(0, &c, 1) != 1)
			break;
		if (c == 18) {
			if (hit && found)
				hi = found;
			continue;
		}
		if (c == 7 || c == 27) {
			rc = 0;
			goto out;
		}
		if (c == '\r' || c == '\n') {
			rc = 1;
			goto take;
		}
		if (c == 127 || c == 8) {
			if (q.n)
				q.p[--q.n] = 0;
			hi = s->hist.n;
			continue;
		}
		if ((unsigned char)c < 32)
			goto take;
		s_ch(&q, c);
		hi = s->hist.n;
	}
take:
	if (found < s->hist.n) {
		b->n = 0;
		if (b->p)
			b->p[0] = 0;
		s_cat(b, (char *)s->hist.p[found]);
		*pos = b->n;
	}
out:
	ed_put("\r\033[K", 4);
	s_free(&q);
	s_free(&line);
	lg(HIBR_LTRC, "history search %s", rc ? "accepted" : "left");
	return rc;
}

/* Finish a line: repaint, leave raw mode and hand back the text. */
char *ed_done(sh *s, est *e, str *b)
{
	char *r, *tp = ed_prompt(s, "TPS1");

	if (tp) {
		lg(HIBR_LTRC, "transient prompt replaces the line");
		e->ps = tp;
		free(e->rps);
		e->rps = 0;
		e->orows = 1;
		e->orow = 0;
	}
	ed_draw(e, b, b->n);
	free(tp);
	ed_put("\r\n", 2);
	ed_off();
	hs_add(s, b->p ? b->p : "");
	s_ch(b, '\n');
	r = xs(b->p);
	return r;
}

/* Finish with the line editor, letting go of the right prompt. */
char *ed_ret(est *e, char *r)
{
	free(e->rps);
	e->rps = 0;
	return r;
}

/* Read one edited line, returning heap memory or NULL at end of input. */
char *ed_line(sh *s, const char *ps)
{
	str b, save, seq;
	size_t pos = 0;
	size_t hi;
	est e;
	char c;
	int esc = 0, intro = 0, meta = 0;
	char *r, *rt = ed_rtext;

	ed_sh = s;
	ed_rtext = 0;
	if (!s->it || !isatty(0) || ed_on() != HIBR_OK) {
		free(rt);
		ed_put(ps, strlen(ps));
		lg(HIBR_LTRC, "no terminal: a line read with nothing read past it");
		return in_line(0, lseek(0, 0, SEEK_CUR) != (off_t)-1);
	}
	s_init(&b);
	s_grow(&b, 0);
	b.p[0] = 0;
	s_init(&save);
	s_init(&seq);
	hi = s->hist.n;
	e.ps = ps;
	e.rps = rt ? rt : ed_prompt(s, "RPS1");
	ed_fresh(&e);
	ed_draw(&e, &b, pos);
	for (;;) {
		if (read(0, &c, 1) != 1) {
			if (errno == EINTR && g_hup) {
				ed_off();
				s_free(&b);
				s_free(&save);
				s_free(&seq);
				return ed_ret(&e, 0);
			}
			if (errno == EINTR && g_int) {
				g_int = 0;
				ed_put("^C\r\n", 4);
				b.n = 0;
				if (b.p)
					b.p[0] = 0;
				pos = 0;
				ed_fresh(&e);
				ed_draw(&e, &b, pos);
				continue;
			}
			if (errno == EINTR) {
				if (tr_pending()) {
					int wasint = tr_ispend(SIGINT);

					lg(HIBR_LDBG, "a trap ran while a line was being typed%s",
					   wasint ? ", and interrupt drops the line" : "");
					ed_put(wasint ? "^C\r\n" : "\r\n", wasint ? 4 : 2);
					ed_off();
					tr_run(s);
					fflush(0);
					ed_on();
					if (wasint) {
						b.n = 0;
						if (b.p)
							b.p[0] = 0;
						pos = 0;
					}
					ed_fresh(&e);
					ed_draw(&e, &b, pos);
				}
				continue;
			}
			if (!b.n) {
				ed_off();
				s_free(&b);
				s_free(&save);
				s_free(&seq);
				return ed_ret(&e, 0);
			}
			break;
		}
		if (esc == 1) {
			esc = 0;
			if (c == '[' || c == 'O') {
				esc = 2;
				intro = c;
				seq.n = 0;
				s_cat(&seq, "");
				continue;
			}
			if (c == 27 && !meta) {
				esc = meta = 1;
				continue;
			}
			meta = 0;
			if (c == 'b')
				pos = ed_wordl(&b, pos);
			else if (c == 'f')
				pos = ed_wordr(&b, pos);
			else
				continue;
			ed_draw(&e, &b, pos);
			continue;
		}
		if (esc == 2) {
			if ((unsigned char)c >= 0x20 && (unsigned char)c < 0x40) {
				s_ch(&seq, c);
				continue;
			}
			esc = 0;
			if (ed_csi(&b, &pos, intro, seq.p, c, meta) &&
			    (c == 'A' || c == 'B')) {
				if (hi == s->hist.n) {
					save.n = 0;
					s_add(&save, b.p ? b.p : "", b.n);
				}
				if (c == 'A' && hi)
					hi--;
				else if (c == 'B' && hi < s->hist.n)
					hi++;
				ed_load(&b, &pos,
					hi < s->hist.n ? (char *)s->hist.p[hi] :
							 save.p);
			}
			meta = 0;
			ed_draw(&e, &b, pos);
			continue;
		}
		switch (c) {
		case '\r':
		case '\n':
			r = ed_done(s, &e, &b);
			s_free(&b);
			s_free(&save);
			s_free(&seq);
			return ed_ret(&e, r);
		case 18:
			if (ed_search(s, &b, &pos)) {
				r = ed_done(s, &e, &b);
				s_free(&b);
				s_free(&save);
				s_free(&seq);
				return ed_ret(&e, r);
			}
			ed_fresh(&e);
			break;
		case 27:
			esc = 1;
			continue;
		case 9:
			ed_tab(s, &e, &b, &pos);
			continue;
		case 3:
			ed_put("^C\r\n", 4);
			ed_off();
			s_free(&b);
			s_free(&save);
			s_free(&seq);
			r = xs("\n");
			return ed_ret(&e, r);
		case 4:
			if (!b.n) {
				ed_put("\r\n", 2);
				ed_off();
				s_free(&b);
				s_free(&save);
				s_free(&seq);
				return ed_ret(&e, 0);
			}
			if (pos < b.n) {
				size_t k = u8next(&b, pos);
				memmove(b.p + pos, b.p + k, b.n - k);
				b.n -= k - pos;
				b.p[b.n] = 0;
			}
			break;
		case 1:
			pos = 0;
			break;
		case 5:
			pos = b.n;
			break;
		case 2:
			pos = u8prev(&b, pos);
			break;
		case 6:
			pos = u8next(&b, pos);
			break;
		case 11:
			b.n = pos;
			b.p[b.n] = 0;
			break;
		case 21:
			memmove(b.p, b.p + pos, b.n - pos);
			b.n -= pos;
			b.p[b.n] = 0;
			pos = 0;
			break;
		case 23:
			if (pos)
				ed_killw(&b, &pos);
			break;
		case 12:
			ed_put("\033[H\033[2J", 7);
			ed_fresh(&e);
			break;
		case 16:
			if (hi) {
				if (hi == s->hist.n) {
					save.n = 0;
					s_add(&save, b.p ? b.p : "", b.n);
				}
				hi--;
				ed_load(&b, &pos, (char *)s->hist.p[hi]);
			}
			break;
		case 14:
			if (hi < s->hist.n) {
				hi++;
				ed_load(&b, &pos,
					hi < s->hist.n ? (char *)s->hist.p[hi] :
							 save.p);
			}
			break;
		case 127:
		case 8:
			if (pos) {
				size_t k = u8prev(&b, pos);
				memmove(b.p + k, b.p + pos, b.n - pos);
				b.n -= pos - k;
				pos = k;
				b.p[b.n] = 0;
			}
			break;
		default: {
			str ch;
			int need, i;
			char cb;
			if ((unsigned char)c < 32)
				break;
			s_init(&ch);
			s_ch(&ch, c);
			need = u8len((unsigned char)c) - 1;
			for (i = 0; i < need; i++) {
				if (read(0, &cb, 1) != 1)
					break;
				s_ch(&ch, cb);
			}
			s_grow(&b, ch.n);
			memmove(b.p + pos + ch.n, b.p + pos, b.n - pos);
			memcpy(b.p + pos, ch.p, ch.n);
			b.n += ch.n;
			pos += ch.n;
			b.p[b.n] = 0;
			s_free(&ch);
			break;
		}
		}
		ed_draw(&e, &b, pos);
	}
	ed_off();
	s_ch(&b, '\n');
	r = xs(b.p);
	s_free(&b);
	s_free(&save);
	s_free(&seq);
	return ed_ret(&e, r);
}

/* Whether the ! at p, in a line, is another construct's and no history word:
   $!, the ${!name} and ${!a[@]} of an expansion, the [!a-z] of a pattern --
   each only when it is closed further on, as bash has it. */
int hx_other(const char *line, const char *p)
{
	if (p > line && p[-1] == '$')
		return 1;
	if (p > line + 1 && p[-1] == '{' && p[-2] == '$')
		return strchr(p, '}') != 0;
	return p > line && p[-1] == '[' && strchr(p, ']') != 0;
}

/* Expand !!, !$, !n, !-n and !prefix against the history list. */
char *hx_expand(sh *s, const char *line, int *changed, int *bad)
{
	str o, key;
	const char *p = line, *ev;
	int sq = 0, dq = 0;
	size_t n = s->hist.n, i;
	long k;

	*changed = 0;
	*bad = 0;
	s_init(&o);
	while (*p) {
		if (*p == '\\' && p[1] && !sq) {
			s_ch(&o, *p++);
			s_ch(&o, *p++);
			continue;
		}
		if (*p == '\'' && !dq)
			sq = !sq;
		else if (*p == '"' && !sq)
			dq = !dq;
		if (*p != '!' || sq || !p[1] || strchr(" \t\n=(\"", p[1]) ||
		    hx_other(line, p)) {
			s_ch(&o, *p++);
			continue;
		}
		ev = 0;
		if (p[1] == '!') {
			ev = n ? (char *)s->hist.p[n - 1] : 0;
			p += 2;
		} else if (p[1] == '$') {
			const char *last = n ? (char *)s->hist.p[n - 1] : 0;
			p += 2;
			if (last) {
				const char *e = last + strlen(last);
				while (e > last && (e[-1] == ' ' || e[-1] == '\t'))
					e--;
				ev = e;
				while (ev > last && ev[-1] != ' ' && ev[-1] != '\t')
					ev--;
				s_init(&key);
				s_add(&key, ev, (size_t)(e - ev));
				s_cat(&o, key.p ? key.p : "");
				s_free(&key);
				*changed = 1;
				continue;
			}
		} else if (isdigit((unsigned char)p[1]) ||
			   (p[1] == '-' && isdigit((unsigned char)p[2]))) {
			char *e;
			k = strtol(p + 1, &e, 10);
			i = k < 0 ? n + (size_t)k : (size_t)k - 1;
			if ((k < 0 && (size_t)(-k) <= n) || (k > 0 && (size_t)k <= n))
				ev = (char *)s->hist.p[i];
			s_init(&key);
			s_add(&key, p, (size_t)(e - p));
			p = e;
			if (!ev) {
				lg(HIBR_LERR, "%s: event not found", key.p);
				s_free(&key);
				*bad = 1;
				break;
			}
			s_free(&key);
		} else {
			const char *b = p + 1;
			s_init(&key);
			p++;
			while (*p && !strchr(" \t\n;&|<>()\"'", *p))
				p++;
			s_add(&key, b, (size_t)(p - b));
			for (i = n; i-- > 0;)
				if (!strncmp((char *)s->hist.p[i], key.p, key.n)) {
					ev = (char *)s->hist.p[i];
					break;
				}
			if (!ev) {
				lg(HIBR_LERR, "!%s: event not found", key.p);
				s_free(&key);
				*bad = 1;
				break;
			}
			s_free(&key);
		}
		if (!ev) {
			lg(HIBR_LERR, "!: event not found");
			*bad = 1;
			break;
		}
		s_cat(&o, ev);
		*changed = 1;
	}
	return o.p ? o.p : xs("");
}
