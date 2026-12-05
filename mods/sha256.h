#ifndef HIBR_SHA256_H
#define HIBR_SHA256_H

#include "hibr.h"

/* SHA-256 (FIPS 180-4), compiled into each module that needs it the way
   b64.c is: the bytes module's `sha256` verb and webserve's session files.
   sha256_hex appends the digest of n bytes at p to v as 64 lower-case hex
   digits; sha256_raw writes the 32 bytes themselves to out. */
void sha256_hex(const unsigned char *p, size_t n, str *v);
void sha256_raw(const unsigned char *p, size_t n, unsigned char *out);

#endif
