/*
 * snapEg.c
 *
 *  Created on: 16.06.2013
 *
 * Copyright (C) 2012-2026 Erica Synths
 * SPDX-License-Identifier: GPL-3.0-only
 *
 * This file is part of the LXR firmware. It is licensed under the GNU General
 * Public License version 3, with the additional permission and terms in
 * NOTICE.md. See LICENSE and NOTICE.md in the root of the repository.
 */

#include "Soundengine/DSPAudio/snapEg.h"
#include "Soundengine/config.h"	//LV2: LXR_RATE_SCALE

#define SNAP_MAX_VALUE 24.f
#define SNAP_REDUCTION 0.2f
//-----------------------------------------------------------------------
void SnapEg_init(SnapEg* eg)
{
	eg->value = 0;
}
//-----------------------------------------------------------------------
void SnapEg_trigger(SnapEg* eg)
{
	eg->value = 1;
	eg->frac = 0;	//LV2
}
//-----------------------------------------------------------------------
float SnapEg_calc(SnapEg* eg, float time)
{
	//LV2: the snap lasts a few engine blocks of 44.1 kHz, as steps of that
	//grid; at another rate an engine block is LXR_RATE_SCALE of them: the
	//44.1 kHz steps averaged over it (the same pitch integral over time)
	if(LXR_RATE_SCALE != 1.f)
	{
		float rem = LXR_RATE_SCALE, ret = 0;
		while(rem > 0 && eg->value > 0)
		{
			const float part = rem < 1.f - eg->frac ? rem : 1.f - eg->frac;
			ret += eg->value * eg->value * SNAP_MAX_VALUE * part;
			eg->frac += part;
			rem -= part;
			if(eg->frac >= 0.9999f)
			{
				eg->frac = 0;
				eg->value -= SNAP_REDUCTION*time;
			}
		}
		return ret / LXR_RATE_SCALE;
	}

	float ret = 0;
	if(eg->value>0)
	{
		ret =  eg->value* eg->value * SNAP_MAX_VALUE;
		eg->value -= SNAP_REDUCTION*time;

	}

	return ret;
}
//-----------------------------------------------------------------------


