/*
 * silence_test.c - the engine's silence skipping (MDT's "skip silent voices
 * and silent blocks", LXR_SKIP_SILENCE) changes nothing for the drum engine:
 *
 *   silence_test OUT.raw
 *
 * Built twice (LXR_SKIP_SILENCE 1 and 0); tests/check_silence.cmake runs
 * both and compares their outputs byte for byte. Every slot runs the drum
 * engine (the snare, cymbal and hi-hat engines have noise oscillators: they
 * draw from one random generator, which silent voices no longer advance,
 * so their noise differs, as MDT documents). Scenarios: hits with gaps
 * longer than the engine's idle second, each FX type with all voices on the
 * FX bus, the DJ filter, the decimation, an LFO; a parameter changed while
 * the engine skips. The skipping build prints and checks how many blocks it
 * skipped.
 *
 * Copyright (C) 2026 Hannes Janetzek
 * SPDX-License-Identifier: GPL-3.0-only
 */
#include "lxr_engine.h"

#include <stdint.h>
#include <stdio.h>
#include <string.h>

#define SECONDS 9

// one scenario: parameter / value pairs (0xffff ends)
typedef struct
{
	const char *name;
	uint16_t pv[16][2];
} Scenario;

static const Scenario scenarios[] = {
	{ "plain", { { 0xffff, 0 } } },
	// all voices to the FX bus (audio out 6, parameters 215..220), dry / wet 60
	{ "distortion", { { 215, 6 }, { 216, 6 }, { 217, 6 }, { 218, 6 }, { 219, 6 }, { 220, 6 }, { 234, 1 }, { 236, 60 },
			  { 0xffff, 0 } } },
	{ "ring", { { 215, 6 }, { 216, 6 }, { 217, 6 }, { 218, 6 }, { 219, 6 }, { 220, 6 }, { 234, 2 }, { 236, 80 },
		    { 238, 70 }, { 0xffff, 0 } } },
	{ "compressor", { { 215, 6 }, { 216, 6 }, { 217, 6 }, { 218, 6 }, { 219, 6 }, { 220, 6 }, { 234, 3 }, { 236, 100 },
			  { 238, 100 }, { 0xffff, 0 } } },
	{ "delay", { { 215, 6 }, { 216, 6 }, { 217, 6 }, { 218, 6 }, { 219, 6 }, { 220, 6 }, { 234, 4 }, { 236, 60 },
		     { 238, 60 }, { 241, 90 }, { 0xffff, 0 } } },
	// the DJ filter on (266: 63 off), then the decimation of a voice and all
	{ "djfilter", { { 266, 30 }, { 267, 60 }, { 0xffff, 0 } } },
	{ "decimation", { { 108, 40 }, { 114, 90 }, { 0xffff, 0 } } },
};

int main (int argc, char **argv)
{
	if (argc != 2)
	{
		fprintf (stderr, "usage: silence_test OUT.raw\n");
		return 2;
	}
	FILE *f = fopen (argv[1], "wb");
	if (!f)
		return 2;
	unsigned long skippedAll = 0;
	for (unsigned s = 0; s < sizeof scenarios / sizeof scenarios[0]; s++)
	{
		const Scenario *sc = &scenarios[s];
		lxr_engine_init ();
		lxr_engine_set_split (LXR_SPLIT_KIT, 0);
		for (uint8_t slot = 0; slot < LXR_ENGINE_SLOTS; slot++)
			lxr_engine_set_engine (slot, 0);
		for (int i = 0; sc->pv[i][0] != 0xffff; i++)
			lxr_engine_set_parameter (sc->pv[i][0], (uint8_t) sc->pv[i][1]);
		unsigned long skipped = 0;
		const int blocks = SECONDS * 44100 / LXR_ENGINE_BLOCK;
		for (int b = 0; b < blocks; b++)
		{
			// a bar of hits (16ths at 120 bpm: 86 blocks per beat), then 2.5 s rest
			const int period = 4 * 86 + 1723;
			const int inPeriod = b % period;
			if (inPeriod < 4 * 86 && inPeriod % 22 == 0)
			{
				const int k = inPeriod / 22;
				lxr_engine_trigger ((uint8_t) (k % 7), (uint8_t) (40 + 87 * (k % 3) / 2), (uint8_t) (LXR_ENGINE_NOTE + k % 5));
			}
			// a change while the engine is (probably) skipping: decay, filter, pan
			if (b == 4 * 86 + 1500)
			{
				lxr_engine_set_parameter (50, 90);
				lxr_engine_set_parameter (95, 20);
			}
			int16_t loL[LXR_ENGINE_BLOCK], loR[LXR_ENGINE_BLOCK], hiL[LXR_ENGINE_BLOCK], hiR[LXR_ENGINE_BLOCK];
			if (!lxr_engine_render_split (loL, loR, hiL, hiR))
			{
				skipped++;
				memset (loL, 0, sizeof loL);
				memset (loR, 0, sizeof loR);
				memset (hiL, 0, sizeof hiL);
				memset (hiR, 0, sizeof hiR);
			}
			fwrite (loL, sizeof loL, 1, f);
			fwrite (loR, sizeof loR, 1, f);
			fwrite (hiL, sizeof hiL, 1, f);
			fwrite (hiR, sizeof hiR, 1, f);
		}
		printf ("%s: %lu of %d blocks skipped\n", sc->name, skipped, blocks);
		skippedAll += skipped;
	}
	fclose (f);
	if (LXR_SKIP_SILENCE && skippedAll == 0)
	{
		printf ("FAIL: the engine skipped no block\n");
		return 1;
	}
	return 0;
}
