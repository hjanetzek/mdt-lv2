/*
 * lz_test.c - the project chunk's codec (engine/Synth_LXR/src/lxr_lz.c):
 *
 *   lz_test                        the tests below
 *   lz_test --encode IN OUT        IN encoded into OUT (tests/codec_test.py:
 *                                  the Python codec writes the same bytes)
 *   lz_test --decode SIZE IN OUT   IN decoded (SIZE bytes) into OUT; exit
 *                                  status 1 if refused
 *
 * Tests: round trips (empty, short, runs, random, periodic, LXR-like
 * pattern and kit data) within lxr_lz_bound(); each cut of an encoded
 * input, and one with a byte appended, refused; random damage (bytes
 * changed, inserted, removed) and random input either refused or decoded
 * without writing past the output (guard bytes after it); a too large
 * input refused by the encoder.
 *
 * Copyright (C) 2026 Hannes Janetzek
 * SPDX-License-Identifier: GPL-3.0-only
 */
#include "lxr_lz.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int failures;

#define CHECK(cond, ...)                                                                                                       \
	do                                                                                                                     \
	{                                                                                                                      \
		if (!(cond))                                                                                                   \
		{                                                                                                              \
			printf ("FAIL: " __VA_ARGS__);                                                                         \
			printf ("\n");                                                                                         \
			failures++;                                                                                            \
		}                                                                                                              \
	} while (0)

static uint32_t rng = 1;

static uint32_t rnd (void)
{
	rng ^= rng << 13;
	rng ^= rng >> 17;
	rng ^= rng << 5;
	return rng;
}

#define GUARD 64

// decode into a buffer of n bytes followed by guard bytes: the result, -2
// if the guard was written
static int decodeGuarded (const uint8_t *in, size_t size, uint8_t *out, size_t n)
{
	memset (out + n, 0xA5, GUARD);
	const int r = lxr_lz_decode (in, size, out, n);
	for (int i = 0; i < GUARD; i++)
	{
		if (out[n + i] != 0xA5)
		{
			return -2;
		}
	}
	return r;
}

// round trip, cuts, an appended byte, damage
static void testVector (const char *name, const uint8_t *data, size_t n, int damage)
{
	const size_t cap = lxr_lz_bound (n);
	uint8_t *enc = malloc (cap + 1), *dec = malloc (n + 1 + GUARD), *bad = malloc (cap + 2);
	const size_t size = lxr_lz_encode (data, n, enc, cap);
	CHECK (size > 0 && size <= cap, "%s: encoded %zu bytes (bound %zu)", name, size, cap);
	if (!size)
	{
		goto out;
	}
	CHECK (lxr_lz_encode (data, n, bad, size - 1) == 0, "%s: encoded into too small a buffer", name);
	CHECK (decodeGuarded (enc, size, dec, n) == 0 && !memcmp (dec, data, n), "%s: round trip", name);
	// every cut refused (all for small inputs, else a sample)
	int cutOk = 1;
	for (size_t cut = 0; cut < size; cut += size < 4096 ? 1 : 1 + rnd () % 97)
	{
		cutOk &= decodeGuarded (enc, cut, dec, n) == -1;
	}
	CHECK (cutOk, "%s: a cut input decoded", name);
	memcpy (bad, enc, size);
	bad[size] = 0;
	CHECK (decodeGuarded (bad, size + 1, dec, n) == -1, "%s: a byte appended: decoded", name);
	if (n)
	{
		CHECK (decodeGuarded (enc, size, dec, n - 1) == -1, "%s: decoded into a smaller size", name);
	}
	CHECK (decodeGuarded (enc, size, dec, n + 1) == -1, "%s: decoded into a larger size", name);
	// damage: never past the output
	int safe = 1;
	for (int i = 0; i < damage; i++)
	{
		size_t m = size;
		memcpy (bad, enc, size);
		const int kind = (int) (rnd () % 3);
		const size_t at = rnd () % size;
		if (kind == 0)
		{
			for (int k = 1 + (int) (rnd () % 3); k; k--)
				bad[rnd () % size] = (uint8_t) rnd ();
		}
		else if (kind == 1)
		{
			memmove (bad + at + 1, bad + at, size - at);
			bad[at] = (uint8_t) rnd ();
			m++;
		}
		else
		{
			memmove (bad + at, bad + at + 1, size - at - 1);
			m--;
		}
		safe &= decodeGuarded (bad, m, dec, n) != -2;
	}
	CHECK (safe, "%s: damaged input written past the output", name);
	printf ("%s: %zu -> %zu bytes, round trip, cuts and damage (%d) refused or safe\n", name, n, size, damage);
out:
	free (enc);
	free (dec);
	free (bad);
}

static uint8_t *readFile (const char *path, size_t *size)
{
	FILE *f = fopen (path, "rb");
	if (!f)
	{
		perror (path);
		return NULL;
	}
	fseek (f, 0, SEEK_END);
	const long n = ftell (f);
	fseek (f, 0, SEEK_SET);
	uint8_t *data = malloc (n > 0 ? (size_t) n : 1);
	*size = n > 0 ? fread (data, 1, (size_t) n, f) : 0;
	fclose (f);
	return data;
}

static int writeFile (const char *path, const uint8_t *data, size_t size)
{
	FILE *f = fopen (path, "wb");
	if (!f || fwrite (data, 1, size, f) != size)
	{
		perror (path);
		return 0;
	}
	return !fclose (f);
}

int main (int argc, char **argv)
{
	if (argc == 4 && !strcmp (argv[1], "--encode"))
	{
		size_t n;
		uint8_t *in = readFile (argv[2], &n);
		uint8_t *out = in ? malloc (lxr_lz_bound (n)) : NULL;
		const size_t size = out ? lxr_lz_encode (in, n, out, lxr_lz_bound (n)) : 0;
		return size && writeFile (argv[3], out, size) ? 0 : 2;
	}
	if (argc == 5 && !strcmp (argv[1], "--decode"))
	{
		size_t size;
		const size_t n = (size_t) strtoul (argv[2], NULL, 10);
		uint8_t *in = readFile (argv[3], &size), *out = malloc (n + GUARD);
		if (!in || !out)
		{
			return 2;
		}
		const int r = decodeGuarded (in, size, out, n);
		return r == -2 ? 3 : r ? 1 : writeFile (argv[4], out, n) ? 0 : 2;
	}
	if (argc != 1)
	{
		fprintf (stderr, "usage: lz_test [--encode IN OUT | --decode SIZE IN OUT]\n");
		return 2;
	}

	static uint8_t buf[300000];
	testVector ("empty", buf, 0, 0);
	buf[0] = 7;
	testVector ("1 byte", buf, 1, 50);
	memcpy (buf, "abcabcab", 8);
	testVector ("8 bytes", buf, 8, 200);
	memset (buf, 0, 100000);
	testVector ("zeros", buf, 100000, 2000);
	for (size_t i = 0; i < 65536; i++)
		buf[i] = (uint8_t) rnd ();
	testVector ("random", buf, 65536, 2000);
	for (size_t i = 0; i < 50000; i++)
		buf[i] = (uint8_t) (i % 7 * 31 + i / 5000);
	testVector ("periodic", buf, 50000, 2000);
	// LXR-like: 64 patterns of mostly default 7-byte steps with a few
	// hits, 64 kits of 266 bytes varied from one
	size_t n = 0;
	for (int pat = 0; pat < 64; pat++)
	{
		for (int i = 0; i < 3663; i++)
		{
			static const uint8_t step[7] = { 127, 100, 63, 255, 0, 255, 0 };
			buf[n + i] = i < 14 ? (uint8_t) ('A' + pat % 26) : i < 3150 ? step[(i - 14) % 7] : 0;
		}
		for (int k = 0; k < 20; k++)
			buf[n + 14 + rnd () % 3600] = (uint8_t) rnd ();
		n += 3663;
	}
	for (int kit = 0; kit < 64; kit++, n += 266)
	{
		for (int i = 0; i < 266; i++)
			buf[n + i] = (uint8_t) (i * 13);
		for (int k = 0; k < 60; k++)
			buf[n + rnd () % 266] = (uint8_t) rnd ();
	}
	testVector ("LXR-like project", buf, n, 3000);
	// random input as a stream
	int safe = 1;
	for (int i = 0; i < 20000; i++)
	{
		uint8_t in[64], out[256 + GUARD];
		const size_t size = rnd () % sizeof in, m = rnd () % 256;
		for (size_t k = 0; k < size; k++)
			in[k] = (uint8_t) (rnd () % 4 ? rnd () % 16 : rnd ());
		safe &= decodeGuarded (in, size, out, m) != -2;
	}
	CHECK (safe, "random input written past the output");
	CHECK (lxr_lz_encode (buf, (size_t) 1 << 21, buf, sizeof buf) == 0, "an input of 2 MiB not refused");
	printf ("random input: refused or safe; 2 MiB refused by the encoder\n");
	if (failures)
	{
		printf ("FAILED (%d)\n", failures);
		return 1;
	}
	printf ("PASSED\n");
	return 0;
}
