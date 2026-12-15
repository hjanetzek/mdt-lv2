/*
 * factory_test.c - the factory pattern presets (edrumsynth.lv2/patterns.ttl,
 * tools/make_factory.py) loaded with lilv as jalv / Zynthian load them, and
 * played:
 *
 *   factory_test PLUGIN_BUNDLE [WAV_DIR] [-v]
 *
 * For each preset of the bank "Factory Patterns": lilv_state_new_from_world(),
 * the plugin instantiated at 48 kHz, lilv_state_restore() (port values and
 * the project), the host's transport rolling at the style's tempo
 * (seq_tempo) from bar 0, and every pattern of the project played in turn
 * (seq_pattern set during the pattern before: the LXR switches at its end),
 * four bars each. Checks: no NaN, a sensible level (peak above -20 dBFS,
 * below 1.0 with less than 0.1 % of samples at full scale), every track
 * the patterns use (the panel's grid outputs) triggered (seq_out_flash), every pattern played (seq_out_playing).
 * WAV_DIR: each render as WAV_DIR/<style>.wav (32 bit float, stereo).
 * Built when lilv is found (pkg-config lilv-0).
 *
 * Copyright (C) 2026 Hannes Janetzek
 * SPDX-License-Identifier: GPL-3.0-only
 */
#include "ports.h"
#include "testhost.h"

#include <lilv/lilv.h>
#include <lv2/atom/atom.h>
#include <lv2/presets/presets.h>
#include <lv2/state/state.h>

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define RATE 48000
#define BLOCK 960
#define BARS_PER_PATTERN 4

static float controls[EDS_NUM_PORTS];
static const LilvPlugin *plugin;
static LilvWorld *world;
static float tempo;

static int portIndex (const char *symbol)
{
	LilvNode *sym = lilv_new_string (world, symbol);
	const LilvPort *port = lilv_plugin_get_port_by_symbol (plugin, sym);
	lilv_node_free (sym);
	return port ? (int) lilv_port_get_index (plugin, port) : -1;
}

static void setValue (const char *symbol, void *data, const void *value, uint32_t size, uint32_t type)
{
	(void) data;
	(void) size;
	const int i = portIndex (symbol);
	if (i >= 0 && type == th_map (LV2_ATOM__Float))
	{
		controls[i] = *(const float *) value;
		if (!strcmp (symbol, "seq_tempo"))
		{
			tempo = controls[i];
		}
	}
}

static uint64_t patternMask;

static LV2_State_Status store (LV2_State_Handle handle, uint32_t key, const void *value, size_t size, uint32_t type,
			       uint32_t flags)
{
	(void) handle;
	(void) flags;
	if (key == th_map (EDS_URI "#project") && type == th_map (LV2_ATOM__Chunk) && size >= 16)
	{
		memcpy (&patternMask, (const uint8_t *) value + 8, 8);	// little endian (x86, ARM)
	}
	return LV2_STATE_SUCCESS;
}

static void writeWav (const char *path, const float *l, const float *r, int frames)
{
	FILE *f = fopen (path, "wb");
	if (!f)
	{
		perror (path);
		return;
	}
	const uint32_t data = (uint32_t) frames * 8, rate = RATE, byteRate = RATE * 8;
	const uint16_t fmt = 3, channels = 2, align = 8, bits = 32;
	const uint32_t riff = 36 + data, fmtSize = 16;
	fwrite ("RIFF", 1, 4, f);
	fwrite (&riff, 4, 1, f);
	fwrite ("WAVEfmt ", 1, 8, f);
	fwrite (&fmtSize, 4, 1, f);
	fwrite (&fmt, 2, 1, f);
	fwrite (&channels, 2, 1, f);
	fwrite (&rate, 4, 1, f);
	fwrite (&byteRate, 4, 1, f);
	fwrite (&align, 2, 1, f);
	fwrite (&bits, 2, 1, f);
	fwrite ("data", 1, 4, f);
	fwrite (&data, 4, 1, f);
	for (int i = 0; i < frames; i++)
	{
		fwrite (&l[i], 4, 1, f);
		fwrite (&r[i], 4, 1, f);
	}
	fclose (f);
}

static void play (const LilvNode *preset, const char *wavDir)
{
	const char *uri = lilv_node_as_uri (preset);
	const char *slug = strrchr (uri, '#') ? strrchr (uri, '#') + 1 : uri;
	if (!strncmp (slug, "pattern_", 8))
	{
		slug += 8;
	}
	LV2_URID_Map *map = th_features ()[0]->data;
	LilvState *state = lilv_state_new_from_world (world, map, preset);
	if (!state)
	{
		TH_CHECK (0, "%s: no state", slug);
		return;
	}
	for (int i = 0; i < EDS_NUM_CONTROLS; i++)
	{
		controls[EDS_PORT_CONTROL0 + i] = eds_controls[i].def;
	}
	for (int i = 0; i < EDS_NUM_PANEL; i++)
	{
		controls[EDS_PORT_PANEL0 + i] = eds_panel[i].def;
	}
	tempo = 0;
	patternMask = 0;
	LilvInstance *inst = lilv_plugin_instantiate (plugin, RATE, th_features ());
	if (!inst)
	{
		fprintf (stderr, "instantiate failed\n");
		exit (2);
	}
	static uint64_t seqBuf[256];
	LV2_Atom_Sequence *seq = (LV2_Atom_Sequence *) seqBuf;
	th_seq_clear (seq);
	static float out[2][BLOCK];
	lilv_instance_connect_port (inst, EDS_PORT_MIDI_IN, seq);
	lilv_instance_connect_port (inst, EDS_PORT_OUT_L, out[0]);
	lilv_instance_connect_port (inst, EDS_PORT_OUT_R, out[1]);
	for (uint32_t i = EDS_PORT_CONTROL0; i < EDS_NUM_PORTS; i++)
	{
		lilv_instance_connect_port (inst, i, &controls[i]);
	}
	lilv_instance_activate (inst);
	lilv_state_restore (state, inst, setValue, NULL, 0, th_features ());
	lilv_instance_run (inst, 0);	// the restored project is installed at a run()'s start
	const LV2_State_Interface *si = lilv_instance_get_extension_data (inst, LV2_STATE__interface);
	si->save (lilv_instance_get_handle (inst), store, NULL, 0, th_features ());

	int patterns[64], numPatterns = 0;
	for (int p = 0; p < 64; p++)
	{
		if (patternMask >> p & 1)
		{
			patterns[numPatterns++] = p;
		}
	}
	TH_CHECK (tempo >= 20 && numPatterns > 0, "%s: tempo %.0f, %d patterns", slug, tempo, numPatterns);
	if (!(tempo >= 20 && numPatterns > 0))
	{
		lilv_instance_free (inst);
		lilv_state_free (state);
		return;
	}
	// the tracks the project's patterns use (a style may leave a voice out):
	// the panel's grid outputs per edited pattern and page
	static const char *const grid[7] = { "seq_out_grid_bd", "seq_out_grid_t1", "seq_out_grid_t2", "seq_out_grid_sd",
					     "seq_out_grid_cy", "seq_out_grid_hhc", "seq_out_grid_hho" };
	const int editPort = portIndex ("seq_edit_pattern"), pagePort = portIndex ("seq_page");
	int used = 0;
	for (int k = 0; k < numPatterns; k++)
	{
		for (int page = 0; page < 4; page++)
		{
			controls[editPort] = (float) patterns[k];
			controls[pagePort] = (float) page;
			lilv_instance_run (inst, 0);
			for (int t = 0; t < 7; t++)
			{
				used |= (controls[portIndex (grid[t])] != 0) << t;
			}
		}
	}
	controls[editPort] = 64;
	controls[pagePort] = 0;
	lilv_instance_run (inst, 0);

	const double bar = 4 * 60.0 / tempo * RATE;
	const int frames = (int) (bar * (BARS_PER_PATTERN * numPatterns));
	float *l = malloc (sizeof (float) * (size_t) frames), *r = malloc (sizeof (float) * (size_t) frames);
	const int flash = portIndex ("seq_out_flash"), playing = portIndex ("seq_out_playing"),
		  patternPort = portIndex ("seq_pattern");
	int flashes = 0, played = 0, nan = 0, clipped = 0;
	uint64_t seen = 0;
	float peak = 0;
	double sum = 0;
	int next = 1;
	for (int pos = 0; pos < frames; pos += BLOCK)
	{
		const int n = pos + BLOCK <= frames ? BLOCK : frames - pos;
		th_seq_clear (seq);
		if (pos == 0)
		{
			th_seq_position (seq, sizeof seqBuf, 0, 0, 1, 0, 0, tempo);
		}
		// the next pattern asked for a bar into this one's turn
		if (next < numPatterns && pos >= (int) (bar * (BARS_PER_PATTERN * (next - 1) + 1)))
		{
			controls[patternPort] = (float) patterns[next++];
		}
		lilv_instance_run (inst, (uint32_t) n);
		flashes |= (int) controls[flash];
		seen |= 1ull << ((int) controls[playing] & 63);
		for (int i = 0; i < n; i++)
		{
			l[pos + i] = out[0][i];
			r[pos + i] = out[1][i];
			for (int c = 0; c < 2; c++)
			{
				const float x = out[c][i];
				if (!isfinite (x))
				{
					nan++;
					continue;
				}
				peak = fabsf (x) > peak ? fabsf (x) : peak;
				clipped += fabsf (x) >= 0.999f;
				sum += (double) x * x;
			}
		}
	}
	for (int k = 0; k < numPatterns; k++)
	{
		played += (int) (seen >> patterns[k] & 1);
	}
	const double rms = sqrt (sum / (2.0 * frames));
	printf ("%-12s %3.0f bpm, %d patterns played of %d, tracks 0x%02x, peak %6.1f dBFS, rms %6.1f dBFS, %d at full "
		"scale\n", slug, tempo, played, numPatterns, flashes, 20 * log10 (peak + 1e-12), 20 * log10 (rms + 1e-12),
		clipped);
	TH_CHECK (!nan, "%s: %d NaN / inf samples", slug, nan);
	TH_CHECK (peak > 0.1f && peak <= 1.f, "%s: peak %.3f", slug, peak);
	TH_CHECK (clipped < frames / 500, "%s: %d samples at full scale", slug, clipped);
	TH_CHECK (rms > 0.01, "%s: rms %.4f", slug, rms);
	TH_CHECK (used && (flashes & used) == used, "%s: tracks triggered 0x%02x (the patterns use 0x%02x)", slug, flashes,
		  used);
	TH_CHECK (played == numPatterns, "%s: %d of %d patterns played", slug, played, numPatterns);
	if (wavDir)
	{
		char path[4096];
		snprintf (path, sizeof path, "%s/%s.wav", wavDir, slug);
		writeWav (path, l, r, frames);
	}
	free (l);
	free (r);
	lilv_instance_deactivate (inst);
	lilv_instance_free (inst);
	lilv_state_free (state);
}

int main (int argc, char **argv)
{
	int args = argc;
	th_verbose = argc > 2 && !strcmp (argv[argc - 1], "-v");
	args -= th_verbose;
	if (args != 2 && args != 3)
	{
		fprintf (stderr, "usage: factory_test PLUGIN_BUNDLE [WAV_DIR] [-v]\n");
		return 2;
	}
	world = lilv_world_new ();
	char uri[8192];
	snprintf (uri, sizeof uri, "file://%s/", argv[1]);
	LilvNode *bundle = lilv_new_uri (world, uri);
	lilv_world_load_bundle (world, bundle);
	LilvNode *puri = lilv_new_uri (world, EDS_URI);
	plugin = lilv_plugins_get_by_uri (lilv_world_get_all_plugins (world), puri);
	if (!plugin)
	{
		fprintf (stderr, "%s: no eDrumSynth\n", argv[1]);
		return 2;
	}
	LilvNode *presetClass = lilv_new_uri (world, LV2_PRESETS__Preset);
	LilvNode *bankProp = lilv_new_uri (world, LV2_PRESETS__bank);
	LilvNode *bank = lilv_new_uri (world, EDS_URI "#bank_patterns");
	LilvNodes *presets = lilv_plugin_get_related (plugin, presetClass);
	int count = 0;
	LILV_FOREACH (nodes, i, presets)
	{
		const LilvNode *preset = lilv_nodes_get (presets, i);
		lilv_world_load_resource (world, preset);
		if (!lilv_world_ask (world, preset, bankProp, bank))
		{
			continue;
		}
		play (preset, args == 3 ? argv[2] : NULL);
		count++;
	}
	TH_CHECK (count >= 8, "%d factory pattern presets (expected at least 8)", count);
	printf ("%s\n", th_failures ? "FAILED" : "all factory pattern presets play");
	lilv_nodes_free (presets);
	lilv_node_free (bank);
	lilv_node_free (bankProp);
	lilv_node_free (presetClass);
	lilv_node_free (puri);
	lilv_node_free (bundle);
	lilv_world_free (world);
	return th_failures ? 1 : 0;
}
