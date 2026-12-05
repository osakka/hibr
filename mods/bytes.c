#include "hibr.h"
#include "b64.h"
#include "sha256.h"
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

int pl_redir(sh *s, int k, const char *t);

#define BY_RANDMAX 65536

/* Read the input a verb names: -f FILE (- for standard input), or else its one text argument. */
int by_in(sh *s, int ac, char **av, const char *verb, str *o)
{
	(void)s;
	if (ac == 4 && !strcmp(av[2], "-f")) {
		if (!strcmp(av[3], "-") ? hibr_rdfd(0, o) < 0 : hibr_slurp(av[3], o) < 0) {
			lg(HIBR_LERR, "bytes %s: %s: %s", verb, av[3], strerror(errno));
			return HIBR_FAIL;
		}
		return HIBR_OK;
	}
	if (ac == 4 && !strcmp(av[2], "--")) {
		s_cat(o, av[3]);
		return HIBR_OK;
	}
	if (ac == 3 && strcmp(av[2], "-f")) {
		s_cat(o, av[2]);
		return HIBR_OK;
	}
	lg(HIBR_LERR, "usage: bytes %s TEXT | bytes %s -f FILE", verb, verb);
	return 2;
}

/* Answer a line of text: into the result slot, and printed unless := is catching it. */
int by_say(sh *s, str *v)
{
	s_ch(v, 0);
	v->n--;
	hibr_ret(s, v->p);
	if (!s->bind)
		printf("%s\n", v->p);
	return HIBR_OK;
}

/* Answer decoded bytes: to -o's file, else into the result slot (refused when they hold a NUL, which a variable cannot), else to standard output as they are. */
int by_out(sh *s, const char *verb, const char *path, str *v)
{
	int fd;

	if (path) {
		if ((s->sopt & O_PLAN) && pl_redir(s, R_OUT, path))
			return HIBR_FAIL;
		fd = open(path, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0666);
		if (fd < 0 || hibr_wrall(fd, v->p, v->n) < 0) {
			lg(HIBR_LERR, "bytes %s: %s: %s", verb, path, strerror(errno));
			if (fd >= 0)
				close(fd);
			return HIBR_FAIL;
		}
		if (close(fd) < 0) {
			lg(HIBR_LERR, "bytes %s: %s: %s", verb, path, strerror(errno));
			return HIBR_FAIL;
		}
		return HIBR_OK;
	}
	if (s->bind) {
		if (v->n && memchr(v->p, 0, v->n)) {
			lg(HIBR_LERR, "bytes %s: the bytes hold a NUL, which a variable cannot; give -o FILE", verb);
			return HIBR_FAIL;
		}
		s_ch(v, 0);
		v->n--;
		hibr_ret(s, v->p);
		return HIBR_OK;
	}
	fflush(stdout);
	if (v->n && hibr_wrall(1, v->p, v->n) < 0) {
		lg(HIBR_LERR, "bytes %s: %s", verb, strerror(errno));
		return HIBR_FAIL;
	}
	return HIBR_OK;
}

/* Take -o FILE from a decoder's arguments, leaving its one text in *txt. */
int by_dargs(int ac, char **av, const char *verb, const char **path, const char **txt)
{
	int i = 2;

	*path = 0;
	if (i + 1 < ac && !strcmp(av[i], "-o")) {
		*path = av[i + 1];
		i += 2;
	}
	if (i < ac && !strcmp(av[i], "--"))
		i++;
	if (i + 1 != ac) {
		lg(HIBR_LERR, "usage: bytes %s [-o FILE] TEXT", verb);
		return 2;
	}
	*txt = av[i];
	return HIBR_OK;
}

/* bytes len: how many bytes, where ${#x} counts characters. */
int by_len(sh *s, int ac, char **av)
{
	str in, v;
	int r;

	s_init(&in);
	s_init(&v);
	if ((r = by_in(s, ac, av, "len", &in)) == HIBR_OK) {
		s_num(&v, (long)in.n);
		r = by_say(s, &v);
	}
	s_free(&in);
	s_free(&v);
	return r;
}

/* bytes hex: each byte as two lower-case hex digits. */
int by_hex(sh *s, int ac, char **av)
{
	static const char d[] = "0123456789abcdef";
	str in, v;
	size_t i;
	int r;

	s_init(&in);
	s_init(&v);
	if ((r = by_in(s, ac, av, "hex", &in)) == HIBR_OK) {
		s_grow(&v, in.n * 2 + 1);
		for (i = 0; i < in.n; i++) {
			s_ch(&v, d[(unsigned char)in.p[i] >> 4]);
			s_ch(&v, d[(unsigned char)in.p[i] & 15]);
		}
		r = by_say(s, &v);
	}
	s_free(&in);
	s_free(&v);
	return r;
}

/* The value of one hex digit, or -1. */
int by_hd(int c)
{
	if (c >= '0' && c <= '9')
		return c - '0';
	if (c >= 'a' && c <= 'f')
		return c - 'a' + 10;
	if (c >= 'A' && c <= 'F')
		return c - 'A' + 10;
	return -1;
}

/* bytes unhex: the bytes an even run of hex digits names, refused whole on anything else. */
int by_unhex(sh *s, int ac, char **av)
{
	const char *path, *t;
	size_t i, n;
	str v;
	int r, a, b;

	if ((r = by_dargs(ac, av, "unhex", &path, &t)) != HIBR_OK)
		return r;
	n = strlen(t);
	if (n % 2) {
		lg(HIBR_LERR, "bytes unhex: an odd number of digits");
		return HIBR_FAIL;
	}
	s_init(&v);
	s_grow(&v, n / 2 + 1);
	for (i = 0; i < n; i += 2) {
		if ((a = by_hd(t[i])) < 0 || (b = by_hd(t[i + 1])) < 0) {
			lg(HIBR_LERR, "bytes unhex: not a hex digit at %ld", (long)(a < 0 ? i : i + 1));
			s_free(&v);
			return HIBR_FAIL;
		}
		s_ch(&v, a << 4 | b);
	}
	r = by_out(s, "unhex", path, &v);
	s_free(&v);
	return r;
}

/* bytes b64: base64, the standard alphabet, padded, on one line. */
int by_b64(sh *s, int ac, char **av)
{
	str in, v;
	int r;

	s_init(&in);
	s_init(&v);
	if ((r = by_in(s, ac, av, "b64", &in)) == HIBR_OK) {
		b64_enc(&v, (const unsigned char *)(in.p ? in.p : ""), in.n);
		r = by_say(s, &v);
	}
	s_free(&in);
	s_free(&v);
	return r;
}

/* bytes unb64: what base64 (either alphabet, line breaks passed over) decodes to, refused whole on any other character. */
int by_unb64(sh *s, int ac, char **av)
{
	const char *path, *t;
	str v;
	int r;

	if ((r = by_dargs(ac, av, "unb64", &path, &t)) != HIBR_OK)
		return r;
	s_init(&v);
	if (b64_dec(&v, t, strlen(t), 1) < 0) {
		lg(HIBR_LERR, "bytes unb64: not base64");
		s_free(&v);
		return HIBR_FAIL;
	}
	r = by_out(s, "unb64", path, &v);
	s_free(&v);
	return r;
}

/* Fill n bytes from the system's random source, a signal never ending the read early. */
int by_fill(unsigned char *p, size_t n)
{
	int fd = open("/dev/urandom", O_RDONLY | O_CLOEXEC);
	size_t got = 0;
	ssize_t k;

	if (fd < 0)
		return -1;
	while (got < n) {
		k = read(fd, p + got, n - got);
		if (k < 0 && errno == EINTR)
			continue;
		if (k <= 0) {
			close(fd);
			return -1;
		}
		got += (size_t)k;
	}
	close(fd);
	return 0;
}

/* bytes rand N: N bytes from the system's random source, as hex. */
int by_rand(sh *s, int ac, char **av)
{
	static const char d[] = "0123456789abcdef";
	unsigned char *p;
	char *e;
	long n;
	size_t i;
	str v;
	int r;

	if (ac != 3) {
		lg(HIBR_LERR, "usage: bytes rand N");
		return 2;
	}
	errno = 0;
	n = strtol(av[2], &e, 10);
	if (errno || e == av[2] || *e || n < 1 || n > BY_RANDMAX) {
		lg(HIBR_LERR, "bytes rand: %s: a count from 1 to %d", av[2], BY_RANDMAX);
		return HIBR_FAIL;
	}
	p = xm((size_t)n);
	if (by_fill(p, (size_t)n) < 0) {
		lg(HIBR_LERR, "bytes rand: /dev/urandom: %s", strerror(errno));
		free(p);
		return HIBR_FAIL;
	}
	s_init(&v);
	s_grow(&v, (size_t)n * 2 + 1);
	for (i = 0; i < (size_t)n; i++) {
		s_ch(&v, d[p[i] >> 4]);
		s_ch(&v, d[p[i] & 15]);
	}
	free(p);
	r = by_say(s, &v);
	s_free(&v);
	return r;
}

/* bytes sha256: the SHA-256 digest of the bytes, as lower-case hex. */
int by_sha(sh *s, int ac, char **av)
{
	str in, v;
	int r;

	s_init(&in);
	s_init(&v);
	if ((r = by_in(s, ac, av, "sha256", &in)) == HIBR_OK) {
		sha256_hex((const unsigned char *)in.p, in.n, &v);
		r = by_say(s, &v);
	}
	s_free(&in);
	s_free(&v);
	return r;
}

/* bytes: text as bytes rather than characters. */
int by_bi(sh *s, int ac, char **av)
{
	const char *sub = ac > 1 ? av[1] : "";

	if (!strcmp(sub, "len"))
		return by_len(s, ac, av);
	if (!strcmp(sub, "hex"))
		return by_hex(s, ac, av);
	if (!strcmp(sub, "unhex"))
		return by_unhex(s, ac, av);
	if (!strcmp(sub, "b64"))
		return by_b64(s, ac, av);
	if (!strcmp(sub, "unb64"))
		return by_unb64(s, ac, av);
	if (!strcmp(sub, "rand"))
		return by_rand(s, ac, av);
	if (!strcmp(sub, "sha256"))
		return by_sha(s, ac, av);
	lg(HIBR_LERR, "usage: bytes len|hex|unhex|b64|unb64|rand|sha256 ...");
	return 2;
}

const hibr_bi by_bis[] = {
	{ "bytes", by_bi, "text as bytes: bytes len|hex|unhex|b64|unb64|rand|sha256" },
	HIBR_BI_END
};

HIBR_MODULE("bytes", "1.1", "text as bytes: length, hex, base64, random, SHA-256",
	    by_bis, 0, 0);
