#include <stdlib.h>
#include <string.h>
#include "sha256.h"

/* SHA-256's round constants (FIPS 180-4, 4.2.2): sixty-four, as the standard fixes. */
static const unsigned sha_k[64] = {
	0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1,
	0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3,
	0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786,
	0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
	0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147,
	0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13,
	0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b,
	0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
	0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a,
	0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208,
	0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2
};

/* A 32-bit word rotated right by n. */
unsigned sha_ror(unsigned x, int n)
{
	return (x >> n) | (x << (32 - n));
}

/* One 64-byte block into SHA-256's eight-word state h; w is the 64-word schedule the standard fixes. */
void sha_blk(unsigned *h, const unsigned char *b, unsigned *w)
{
	unsigned a, c, d, e, f, g, k, x, t1, t2;
	int i;

	for (i = 0; i < 16; i++)
		w[i] = (unsigned)b[4 * i] << 24 | (unsigned)b[4 * i + 1] << 16 |
		       (unsigned)b[4 * i + 2] << 8 | b[4 * i + 3];
	for (i = 16; i < 64; i++)
		w[i] = (sha_ror(w[i - 2], 17) ^ sha_ror(w[i - 2], 19) ^ (w[i - 2] >> 10)) +
		       w[i - 7] +
		       (sha_ror(w[i - 15], 7) ^ sha_ror(w[i - 15], 18) ^ (w[i - 15] >> 3)) +
		       w[i - 16];
	a = h[0]; x = h[1]; c = h[2]; d = h[3];
	e = h[4]; f = h[5]; g = h[6]; k = h[7];
	for (i = 0; i < 64; i++) {
		t1 = k + (sha_ror(e, 6) ^ sha_ror(e, 11) ^ sha_ror(e, 25)) +
		     ((e & f) ^ (~e & g)) + sha_k[i] + w[i];
		t2 = (sha_ror(a, 2) ^ sha_ror(a, 13) ^ sha_ror(a, 22)) +
		     ((a & x) ^ (a & c) ^ (x & c));
		k = g; g = f; f = e; e = d + t1;
		d = c; c = x; x = a; a = t1 + t2;
	}
	h[0] += a; h[1] += x; h[2] += c; h[3] += d;
	h[4] += e; h[5] += f; h[6] += g; h[7] += k;
}

/* SHA-256 of n bytes at p, its 32 bytes written to out. */
void sha256_raw(const unsigned char *p, size_t n, unsigned char *out)
{
	unsigned h[8] = { 0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
			  0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19 };
	unsigned *w = xm(64 * sizeof *w);
	unsigned char *tail = xm(128);
	size_t i, full = n / 64 * 64, rest = n - full, tn;
	unsigned long long bits = (unsigned long long)n * 8;

	for (i = 0; i < full; i += 64)
		sha_blk(h, p + i, w);
	memset(tail, 0, 128);
	if (rest)
		memcpy(tail, p + full, rest);
	tail[rest] = 0x80;
	tn = rest + 1 + 8 > 64 ? 128 : 64;
	for (i = 0; i < 8; i++)
		tail[tn - 1 - i] = (unsigned char)(bits >> (8 * i));
	for (i = 0; i < tn; i += 64)
		sha_blk(h, tail + i, w);
	for (i = 0; i < 32; i++)
		out[i] = (unsigned char)(h[i / 4] >> (24 - 8 * (i % 4)));
	free(w);
	free(tail);
}

/* SHA-256 of n bytes at p, as 64 lower-case hex digits appended to v. */
void sha256_hex(const unsigned char *p, size_t n, str *v)
{
	static const char d[] = "0123456789abcdef";
	/* A digest is 32 bytes, as FIPS 180-4 fixes. */
	unsigned char out[32];
	int i;

	sha256_raw(p, n, out);
	for (i = 0; i < 32; i++) {
		s_ch(v, d[out[i] >> 4]);
		s_ch(v, d[out[i] & 15]);
	}
}

