/*
 * lxr_lz.h - the byte codec of the project chunk (lxr_sequencer.c): LZ77
 * with the whole input as the window, no entropy coding. The encoder is
 * deterministic and specified to the byte (lxr_lz.c), so that
 * tools/edsbundle.py writes the same bytes for the same input.
 *
 * Not for the audio thread: the encoder allocates its tables (malloc).
 *
 * Copyright (C) 2026 Hannes Janetzek
 * SPDX-License-Identifier: GPL-3.0-only
 */
#ifndef LXR_LZ_H_
#define LXR_LZ_H_

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

// the most bytes n input bytes encode to (n below 2^21)
size_t lxr_lz_bound (size_t n);
// in (n bytes, below 2^21) encoded into out (cap bytes): the size written,
// 0 if it doesn't fit or there is no memory
size_t lxr_lz_encode (const uint8_t *in, size_t n, uint8_t *out, size_t cap);
// in (size bytes) decoded into out, which it must fill exactly (n bytes)
// with no input left over: 0, or -1 for a damaged or cut input (out
// then holds garbage)
int lxr_lz_decode (const uint8_t *in, size_t size, uint8_t *out, size_t n);

#ifdef __cplusplus
}
#endif

#endif
