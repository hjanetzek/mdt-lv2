/*
 * rate_eval.c - what the engine's sample rate changes: renders single
 * voices and features with the engine at one rate and prints measurements
 * (pitch, EG times, transient length, LFO rate, filter gain, FX delay time,
 * decimation, limiter recovery, DJ filter, noise):
 *
 *   rate_eval [RATE]	# RATE: the engine's run-time rate (lxr_engine_set_rate())
 *
 * The values are in physical units (Hz, ms, dB), so renders at different
 * rates compare directly; tests/rate_test.cmake runs it at 44.1, 48 and
 * 96 kHz and checks each value against 44.1 kHz's within its tolerance
 * (`=` lines: same, `~` lines: within a tolerance, see below).
 * Output lines: NAME VALUE TOLERANCE (relative; 0: informational).
 *
 * Copyright (C) 2026 Hannes Janetzek
 * SPDX-License-Identifier: GPL-3.0-only
 */
#include "lxr_engine.h"
// the engine's transient generator and snap EG (global functions of its unit)
#include "Soundengine/DSPAudio/snapEg.h"
#include "Soundengine/DSPAudio/transientGenerator.h"

#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static double fs;
static float *out;	// the left channel, mono
static int frames;

static void reset (void)
{
	lxr_engine_init ();
	lxr_engine_set_split (LXR_SPLIT_LO, 0);
	for (uint8_t slot = 0; slot < LXR_ENGINE_SLOTS; slot++)
		lxr_engine_set_engine (slot, 0);
	lxr_engine_set_parameter (302, 0);	// the limiter off (unless a test wants it)
}

static void set (uint16_t p, uint8_t v)
{
	lxr_engine_set_parameter (p, v);
}

// renders seconds, the triggers given as (time in s, track, velocity) up to a negative time
typedef struct
{
	double t;
	int track, velocity;
} Hit;

static void render (double seconds, const Hit *hits)
{
	frames = (int) (seconds * fs);
	free (out);
	out = calloc ((size_t) frames + LXR_ENGINE_BLOCK, sizeof (float));
	for (int pos = 0; pos < frames; pos += LXR_ENGINE_BLOCK)
	{
		for (const Hit *h = hits; h && h->t >= 0; h++)
		{
			const int f = (int) (h->t * fs);
			if (f >= pos && f < pos + LXR_ENGINE_BLOCK)
				lxr_engine_trigger ((uint8_t) h->track, (uint8_t) h->velocity, LXR_ENGINE_NOTE);
		}
		int16_t l[LXR_ENGINE_BLOCK] = { 0 }, r[LXR_ENGINE_BLOCK] = { 0 };
		lxr_engine_render (l, r);
		for (int i = 0; i < LXR_ENGINE_BLOCK; i++)
			out[pos + i] = l[i] / 32768.f;
	}
}

static const Hit hit0[] = { { 0.0, 0, 127 }, { -1, 0, 0 } };

// ---- measurements ----

// frequency from rising zero crossings (interpolated), from..to in seconds
static double frequency (const float *x, double from, double to)
{
	const int a = (int) (from * fs), b = (int) (to * fs) < frames ? (int) (to * fs) : frames;
	double first = -1, last = -1;
	int n = 0;
	for (int i = a + 1; i < b; i++)
	{
		if (x[i - 1] < 0 && x[i] >= 0)
		{
			const double t = i - 1 + x[i - 1] / (x[i - 1] - x[i]);
			if (first < 0)
				first = t;
			else
				n++;
			last = t;
		}
	}
	return n > 0 ? n * fs / (last - first) : 0;
}

static double rmsAt (const float *x, double from, double to)
{
	const int a = (int) (from * fs), b = (int) (to * fs) < frames ? (int) (to * fs) : frames;
	double s = 0;
	for (int i = a; i < b; i++)
		s += (double) x[i] * x[i];
	return b > a ? sqrt (s / (b - a)) : 0;
}

static double dB (double v)
{
	return 20 * log10 (v + 1e-12);
}

// the envelope (RMS in windows of 5 periods of the 261.6 Hz tone): the time
// (ms) after its peak where it first falls drop dB below the peak
static double decayTime (const float *x, double drop)
{
	const double w = 5 / 261.564;
	double peak = 0, tPeak = 0;
	for (double t = 0; t + w < frames / fs; t += 0.0005)
	{
		const double r = rmsAt (x, t, t + w);
		if (r > peak)
		{
			peak = r;
			tPeak = t;
		}
	}
	for (double t = tPeak; t + w < frames / fs; t += 0.0005)
	{
		if (dB (rmsAt (x, t, t + w)) < dB (peak) - drop)
			return 1000 * (t - tPeak);
	}
	return 1000 * frames / fs;
}

// the time (ms) the envelope (5 periods of the 261.6 Hz tone) takes to reach 1 dB below the
// level at the end
static double attackTime (const float *x)
{
	const double w = 5 / 261.564, end = dB (rmsAt (x, frames / fs - 0.2, frames / fs));
	for (double t = 0; t + w < frames / fs; t += 0.001)
	{
		if (dB (rmsAt (x, t, t + w)) > end - 1)
			return 1000 * t;
	}
	return -1;
}

// the rate (Hz) of a periodic modulation of the pitch: the pitch in 4 ms
// windows, its crossings of its mean over from..to
static double modulationRate (const float *x, double from, double to)
{
	const double w = 0.004;
	const int n = (int) ((to - from) / w);
	double *p = malloc (sizeof (double) * (size_t) n), mean = 0;
	for (int i = 0; i < n; i++)
	{
		p[i] = frequency (x, from + i * w, from + (i + 1) * w + 0.004);
		mean += p[i] / n;
	}
	double first = -1, last = -1;
	int c = 0;
	for (int i = 1; i < n; i++)
	{
		if (p[i - 1] < mean && p[i] >= mean)
		{
			const double t = i - 1 + (mean - p[i - 1]) / (p[i] - p[i - 1]);
			if (first < 0)
				first = t;
			else
				c++;
			last = t;
		}
	}
	free (p);
	return c > 0 ? c / ((last - first) * w) : 0;
}

// the onsets of bursts (ms): the envelope (1 ms) rising above -30 dB of the
// peak after it was below -50 dB
static int onsets (const float *x, double *ms, int max)
{
	const double w = 0.001;
	double peak = 0;
	for (double t = 0; t + w < frames / fs; t += w)
		peak = fmax (peak, rmsAt (x, t, t + w));
	int n = 0, quiet = 1;
	for (double t = 0; t + w < frames / fs && n < max; t += w / 4)
	{
		const double l = dB (rmsAt (x, t, t + w)) - dB (peak);
		if (quiet && l > -30)
		{
			ms[n++] = 1000 * t;
			quiet = 0;
		}
		else if (l < -50)
			quiet = 1;
	}
	return n;
}

// the decimator's rate: its held samples, through the engine's DC blocker
// (y[i] = x[i] - x[i-1] + r y[i-1]: a held x gives y[i] = r y[i-1], up to
// the int16 rounding), counted as the samples that are not
static double holdRate (const float *x, double from, double to)
{
	const int a = (int) (from * fs), b = (int) (to * fs);
	const float r = 1.f - 2.f * (float) M_PI * 10.f / (float) fs;
	int changes = 0;
	for (int i = a + 1; i < b; i++)
		if (fabsf (x[i] - r * x[i - 1]) > 2.5f / 32768.f)
			changes++;
	return changes * fs / (b - a);
}

static void print (const char *name, double value, double tolerance)
{
	printf ("%-28s %12.4f %g\n", name, value, tolerance);
}

int main (int argc, char **argv)
{
	fs = argc > 1 ? atof (argv[1]) : LXR_SAMPLE_RATE;
#ifdef LXR_ENGINE_RUNTIME_RATE
	lxr_engine_set_rate ((float) fs);
#else
	if (fs != LXR_SAMPLE_RATE)
	{
		fprintf (stderr, "this build runs at %d Hz only\n", LXR_SAMPLE_RATE);
		return 2;
	}
#endif

	// the bass drum's oscillator, steady (no pitch EG, no decay): pitch
	const uint8_t coarse[] = { 31, 60, 100 };
	for (unsigned i = 0; i < sizeof coarse; i++)
	{
		reset ();
		set (74, 0);
		set (50, 127);
		set (8, coarse[i]);
		render (1.0, hit0);
		char name[64];
		snprintf (name, sizeof name, "osc_hz_coarse%d", coarse[i]);
		print (name, frequency (out, 0.2, 0.9), 0.002);
	}

	// the amp EG: attack, decay to -20 / -40 dB
	reset ();
	set (74, 0);
	set (8, 60);
	set (50, 40);
	render (2.0, hit0);
	print ("ampeg_decay40_ms_20dB", decayTime (out, 20), 0.03);
	print ("ampeg_decay40_ms_40dB", decayTime (out, 40), 0.03);
	reset ();
	set (74, 0);
	set (8, 60);
	set (50, 90);
	render (6.0, hit0);
	print ("ampeg_decay90_ms_20dB", decayTime (out, 20), 0.03);
	reset ();
	set (74, 0);
	set (8, 60);
	set (49, 70);
	set (50, 127);
	render (2.0, hit0);
	print ("ampeg_attack70_ms", attackTime (out), 0.05);

	// the mod EG's pitch sweep (the init kit's bass drum: decay 26, amount 44)
	reset ();
	set (8, 60);
	set (50, 127);
	render (1.0, hit0);
	print ("modeg_hz_2_12ms", frequency (out, 0.002, 0.012), 0.02);
	print ("modeg_hz_20_40ms", frequency (out, 0.020, 0.040), 0.02);
	print ("modeg_hz_60_100ms", frequency (out, 0.060, 0.100), 0.02);
	print ("modeg_hz_settled", frequency (out, 0.5, 0.9), 0.002);

	// FM: the FM osc alone (mode 1 mixes the oscillators: amount 127 = the mod osc only)
	reset ();
	set (74, 0);
	set (50, 127);
	set (134, 1);
	set (82, 127);
	set (83, 90);
	render (1.0, hit0);
	print ("fm_osc_hz", frequency (out, 0.2, 0.9), 0.002);

	// the transient generator alone (in a voice its sum with the oscillator
	// saturates): a sample's length at pitch factors 0.5, 1, 2 (the
	// samples are 44.1 kHz data), and its first zero crossing
	const uint8_t waves[] = { 2, 5, 13 };
	const float pitches[] = { 0.5f, 1.f, 2.f };
	for (unsigned w = 0; w < sizeof waves; w++)
	{
		for (unsigned k = 0; k < 3; k++)
		{
			TransientGenerator tg;
			transient_init (&tg);
			tg.waveform = waves[w];
			tg.pitch = pitches[k];
			transient_trigger (&tg);
			int n = 0, last = 0;
			int16_t b[LXR_ENGINE_BLOCK];
			while (n < (int) fs)
			{
				transient_calcBlock (&tg, b, LXR_ENGINE_BLOCK);
				for (int i = 0; i < LXR_ENGINE_BLOCK; i++)
					if (b[i] != 0)
						last = n + i;
				n += LXR_ENGINE_BLOCK;
			}
			char name[64];
			snprintf (name, sizeof name, "transient%d_p%.1f_ms", waves[w], (double) pitches[k]);
			print (name, 1000 * (last + 1) / fs, 0.005);
		}
	}
	// the snap (transient 0): an EG of the oscillator's pitch, per engine
	// block: its integral (the extra phase, in ms at the base pitch) and its
	// length, at the pitch factors 0.5 and 2 (transient frequency)
	for (unsigned k = 0; k < 3; k += 2)
	{
		SnapEg eg;
		SnapEg_init (&eg);
		SnapEg_trigger (&eg);
		double integral = 0;
		int blocks = 0;
		while (eg.value > 0 && blocks < 10000)
		{
			integral += SnapEg_calc (&eg, pitches[k]) * LXR_ENGINE_BLOCK / fs;
			blocks++;
		}
		char name[64];
		snprintf (name, sizeof name, "snap_p%.1f_integral_ms", (double) pitches[k]);
		print (name, 1000 * integral, 0.15);
		snprintf (name, sizeof name, "snap_p%.1f_length_ms", (double) pitches[k]);
		print (name, 1000 * blocks * LXR_ENGINE_BLOCK / fs, 0);	// in engine blocks: informational
	}

	// the LFO on the oscillator's pitch: free, and synced (1/4 at 120 bpm)
	const uint8_t lfoSync[] = { 0, 4 };
	for (unsigned k = 0; k < sizeof lfoSync; k++)
	{
		reset ();
		set (74, 0);
		set (8, 60);
		set (50, 127);
		set (167, 2);	// BD Osc Coarse
		set (121, 30);
		set (115, 40);
		set (179, lfoSync[k]);
		render (4.0, hit0);
		char name[64];
		snprintf (name, sizeof name, "lfo_sync%d_hz", lfoSync[k]);
		print (name, modulationRate (out, 0.1, 3.9), 0.02);
	}

	// the filter: a tone (about 1.6 kHz) through the low pass (type 0) at
	// cutoffs, against the open filter; band pass, high pass; resonance
	const struct
	{
		uint8_t type, cutoff, reso;
	} filt[] = { { 0, 60, 0 }, { 0, 80, 0 }, { 0, 70, 100 }, { 2, 60, 0 }, { 1, 90, 0 } };
	reset ();
	set (74, 0);
	set (8, 100);
	set (50, 127);
	render (0.5, hit0);
	const double open = rmsAt (out, 0.2, 0.45);
	print ("filter_tone_hz", frequency (out, 0.2, 0.45), 0.002);
	for (unsigned k = 0; k < sizeof filt / sizeof filt[0]; k++)
	{
		reset ();
		set (74, 0);
		set (8, 100);
		set (50, 127);
		set (191, filt[k].type);
		set (37, filt[k].cutoff);
		set (43, filt[k].reso);
		render (0.5, hit0);
		char name[64];
		snprintf (name, sizeof name, "filter_t%d_c%d_r%d_dB", filt[k].type, filt[k].cutoff, filt[k].reso);
		print (name, dB (rmsAt (out, 0.2, 0.45)) - dB (open), -0.5);	// absolute tolerance: 0.5 dB
	}

	// the decimation ("sample rate"): the hold rate of the voice's and the
	// overall decimator
	reset ();
	set (74, 0);
	set (8, 100);
	set (50, 127);
	set (108, 40);
	render (0.5, hit0);
	print ("decimation_voice40_hz", holdRate (out, 0.1, 0.45), 0.02);
	reset ();
	set (74, 0);
	set (8, 100);
	set (50, 127);
	set (114, 80);
	render (0.5, hit0);
	print ("decimation_all80_hz", holdRate (out, 0.1, 0.45), 0.02);

	// the FX bus' delay: a short hit on the bus, the echoes' onsets
	const uint8_t delayTimes[] = { 50, 90, 120 };
	for (unsigned k = 0; k < sizeof delayTimes; k++)
	{
		reset ();
		set (74, 0);
		set (8, 60);
		set (50, 5);
		set (215, 6);
		set (234, 4);
		set (236, 50);
		set (245, 0);	// delay type
		set (238, delayTimes[k]);	// time, range, tone, feedback
		set (239, delayTimes[k] == 120 ? 127 : 64);	// range: the longest at 127
		set (240, 127);
		set (241, 40);
		render (3.0, hit0);
		double on[8];
		const int n = onsets (out, on, 8);
		char name[64];
		snprintf (name, sizeof name, "delay_t%d_echo_ms", delayTimes[k]);
		print (name, n > 1 ? on[1] - on[0] : -1, 0.02);
	}

	// the limiter: a short, loud, driven bass drum (49 Hz) over a steady
	// quiet tom 1 (2.6 kHz); the tom's level (first difference: the bass
	// drum 34 dB down) recovering after the bass drum, from 100 ms on
	{
		reset ();
		set (302, 1);
		// bass drum, tom 2, slots 4 and 5 (drum engines): loud, short, driven
		const uint16_t coarseP[] = { 8, 12, 14, 16 }, decayP[] = { 50, 54, 56, 58 }, driveP[] = { 102, 104, 105, 106 },
			       volP[] = { 88, 90, 91, 92 }, pitchP[] = { 74, 76, 77, 30 };
		for (int v = 0; v < 4; v++)
		{
			set (coarseP[v], 31);
			set (decayP[v], 5);
			set (driveP[v], 127);
			set (volP[v], 127);
			set (pitchP[v], 0);
		}
		set (75, 0);	// tom 1: no pitch EG, steady, quiet
		set (52, 127);
		set (89, 70);
		set (10, 100);
		const Hit h[] = { { 0.0, 1, 127 }, { 0.3, 0, 127 }, { 0.3, 2, 127 }, { 0.3, 3, 127 }, { 0.3, 4, 127 }, { -1, 0, 0 } };
		render (2.5, h);
		for (int i = frames - 1; i > 0; i--)
			out[i] -= out[i - 1];
		const double steady = dB (rmsAt (out, 2.0, 2.4)), before = dB (rmsAt (out, 0.2, 0.29));
		double t1 = -1, low = 0;
		for (double t = 0.4; t < 2.0; t += 0.001)
		{
			const double l = dB (rmsAt (out, t, t + 0.005)) - steady;
			low = l < low ? l : low;
			if (l > -1.0)
			{
				t1 = t;
				break;
			}
		}
		print ("limiter_before_dB", before - steady, -0.2);
		print ("limiter_at_400ms_dB", low, -0.5);
		print ("limiter_recovery_1dB_ms", 1000 * (t1 - 0.3), 0.05);
	}

	// the DJ filter (266: 63 off; below low pass, above high pass)
	const uint8_t dj[] = { 30, 100 };
	for (unsigned k = 0; k < sizeof dj; k++)
	{
		reset ();
		set (74, 0);
		set (8, 100);
		set (50, 127);
		set (266, dj[k]);
		set (267, 40);
		render (0.5, hit0);
		char name[64];
		snprintf (name, sizeof name, "djfilter_%d_dB", dj[k]);
		print (name, dB (rmsAt (out, 0.2, 0.45)) - dB (open), -0.5);
	}

	// the FX bus' distortion (its tone filter) on a tone
	reset ();
	set (74, 0);
	set (8, 100);
	set (50, 127);
	set (215, 6);
	set (234, 1);
	set (236, 100);
	set (238, 40);	// drive, color, tone, volume
	set (239, 64);
	set (240, 64);
	set (241, 100);
	render (0.5, hit0);
	print ("distortion_dB", dB (rmsAt (out, 0.2, 0.45)) - dB (open), -0.5);

	// the snare engine's noise (snare on slot 4: noise only): zero crossings
	reset ();
	lxr_engine_set_engine (3, 1);
	set (56, 127);
	set (28, 127);	// noise mix: noise only
	set (27, 60);	// noise frequency
	const Hit sn[] = { { 0.0, 3, 127 }, { -1, 0, 0 } };
	render (1.0, sn);
	print ("snare_noise_zc_hz", frequency (out, 0.1, 0.9), 0.1);
	print ("snare_noise_rms_dB", dB (rmsAt (out, 0.1, 0.9)), -1.0);
	free (out);
	return 0;
}
