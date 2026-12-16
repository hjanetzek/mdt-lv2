/*
 * lxr_lz.c - the project chunk's byte codec (lxr_lz.h).
 *
 * The stream: sequences of a literal run and a match,
 *   varint L, L literal bytes, [varint M - 4, varint D - 1]
 * (varint: LEB128, 7 bits per byte, low first, at most 5 bytes): copy L
 * bytes, then the M (>= 4) bytes found D (>= 1) bytes back in the output
 * (they may overlap what they write). The output's size is known to the
 * reader; the last sequence ends with its literals exactly there, and no
 * input may follow.
 *
 * The encoder (tools/edsbundle.py lz_encode() is the same, byte for byte):
 * - hash(p) = (u32 little endian at p) * 2654435761 mod 2^32 >> 17, for
 *   positions p with 4 bytes left; each position goes into its hash's
 *   chain (newest first) once, in order, before positions after it are
 *   searched;
 * - search(p): the longest match among the first 64 entries of p's chain
 *   (lengths up to the end of the input; the first, i.e. nearest, of equal
 *   lengths; stopping at one reaching the end), if at least 4;
 * - greedy with one step of lazy matching: a match at p is replaced by the
 *   one at p + 1 (p a literal) if that is longer; after a match the next
 *   search is at its end.
 *
 * Copyright (C) 2026 Hannes Janetzek
 * SPDX-License-Identifier: GPL-3.0-only
 */
#include "lxr_lz.h"

#include <stdlib.h>

#define MIN_MATCH	4
#define HASH_BITS	15
#define CHAIN_DEPTH	64
#define MAX_INPUT	((size_t) 1 << 21)	// offsets in 3 varint bytes (the bound)

size_t lxr_lz_bound (size_t n)
{
	// a match costs at most its length; a literal run's varint 1 byte plus
	// one per 128 literals; at most n / 4 + 1 runs
	return n + n / 4 + n / 64 + 16;
}

typedef struct
{
	uint8_t *o, *end;
} Out;

static int putVarint (Out *w, size_t v)
{
	do
	{
		if (w->o == w->end)
		{
			return 0;
		}
		*w->o++ = (uint8_t) (v < 0x80 ? v : (v & 0x7F) | 0x80);
		v >>= 7;
	} while (v);
	return 1;
}

static int putSequence (Out *w, const uint8_t *lit, size_t n, size_t len, size_t dist)
{
	if (!putVarint (w, n) || (size_t) (w->end - w->o) < n)
	{
		return 0;
	}
	for (size_t i = 0; i < n; i++)
	{
		*w->o++ = lit[i];
	}
	return !len || (putVarint (w, len - MIN_MATCH) && putVarint (w, dist - 1));
}

typedef struct
{
	const uint8_t *in;
	size_t n, inserted;
	int32_t *head, *prev;
} Matcher;

static uint32_t hashAt (const uint8_t *p)
{
	const uint32_t v = (uint32_t) p[0] | (uint32_t) p[1] << 8 | (uint32_t) p[2] << 16 | (uint32_t) p[3] << 24;
	return (uint32_t) (v * 2654435761u) >> (32 - HASH_BITS);
}

// the positions before p into their chains
static void insertUpTo (Matcher *m, size_t p)
{
	for (; m->inserted < p; m->inserted++)
	{
		if (m->inserted + MIN_MATCH <= m->n)
		{
			const uint32_t h = hashAt (m->in + m->inserted);
			m->prev[m->inserted] = m->head[h];
			m->head[h] = (int32_t) m->inserted;
		}
	}
}

// the longest match at p (0 if none of MIN_MATCH), its distance in *dist
static size_t search (const Matcher *m, size_t p, size_t *dist)
{
	if (p + MIN_MATCH > m->n)
	{
		return 0;
	}
	const size_t limit = m->n - p;
	size_t best = 0;
	int32_t c = m->head[hashAt (m->in + p)];
	for (int depth = CHAIN_DEPTH; c >= 0 && depth; depth--, c = m->prev[c])
	{
		const uint8_t *a = m->in + c, *b = m->in + p;
		size_t len = 0;
		while (len < limit && a[len] == b[len])
		{
			len++;
		}
		if (len > best)
		{
			best = len;
			*dist = p - (size_t) c;
			if (len == limit)
			{
				break;
			}
		}
	}
	return best >= MIN_MATCH ? best : 0;
}

size_t lxr_lz_encode (const uint8_t *in, size_t n, uint8_t *out, size_t cap)
{
	if (n >= MAX_INPUT)
	{
		return 0;
	}
	Matcher m = { in, n, 0, malloc (sizeof (int32_t) << HASH_BITS), malloc (sizeof (int32_t) * (n ? n : 1)) };
	Out w = { out, out + cap };
	int ok = m.head && m.prev;
	if (ok)
	{
		for (size_t i = 0; i < (size_t) 1 << HASH_BITS; i++)
		{
			m.head[i] = -1;
		}
	}
	size_t pos = 0, lit = 0;
	while (ok && pos < n)
	{
		insertUpTo (&m, pos);
		size_t dist = 0, len = search (&m, pos, &dist);
		if (len && pos + 1 < n)
		{
			insertUpTo (&m, pos + 1);
			size_t dist2 = 0;
			const size_t len2 = search (&m, pos + 1, &dist2);
			if (len2 > len)
			{
				pos++;
				len = len2;
				dist = dist2;
			}
		}
		if (len)
		{
			ok = putSequence (&w, in + lit, pos - lit, len, dist);
			pos += len;
			lit = pos;
		}
		else
		{
			pos++;
		}
	}
	ok = ok && putSequence (&w, in + lit, n - lit, 0, 0);
	free (m.head);
	free (m.prev);
	return ok ? (size_t) (w.o - out) : 0;
}

// a varint (at most 5 bytes) into *v: 0 if cut or too long
static int getVarint (const uint8_t **in, const uint8_t *end, uint64_t *v)
{
	*v = 0;
	for (int shift = 0; shift <= 28; shift += 7)
	{
		if (*in == end)
		{
			return 0;
		}
		const uint8_t b = *(*in)++;
		*v |= (uint64_t) (b & 0x7F) << shift;
		if (b < 0x80)
		{
			return 1;
		}
	}
	return 0;
}

int lxr_lz_decode (const uint8_t *in, size_t size, uint8_t *out, size_t n)
{
	const uint8_t *end = in + size;
	size_t o = 0;
	for (;;)
	{
		uint64_t lits, len, dist;
		if (!getVarint (&in, end, &lits) || lits > n - o || lits > (size_t) (end - in))
		{
			return -1;
		}
		for (size_t i = 0; i < lits; i++)
		{
			out[o++] = *in++;
		}
		if (o == n)
		{
			return in == end ? 0 : -1;
		}
		if (!getVarint (&in, end, &len) || !getVarint (&in, end, &dist) || n - o < MIN_MATCH || len > n - o - MIN_MATCH
		    || dist >= o)
		{
			return -1;
		}
		len += MIN_MATCH;
		dist++;
		for (size_t i = 0; i < len; i++, o++)
		{
			out[o] = out[o - dist];
		}
	}
}
