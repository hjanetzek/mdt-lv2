/*
 * FxRamBuffer.c
 *
 *  Created on: 30.08.2020
 *      Author: julian
 *
 * Copyright (C) 2012-2026 Erica Synths
 * SPDX-License-Identifier: GPL-3.0-only
 *
 * This file is part of the LXR firmware. It is licensed under the GNU General
 * Public License version 3, with the additional permission and terms in
 * NOTICE.md. See LICENSE and NOTICE.md in the root of the repository.
 */


#include "Soundengine/DSPAudio/FX/FxRamBuffer.h"

LXR_FX_RAM __fp16 FX_BUFFER[FX_BUFFER_MAX+1];	// MDT: LXR_FX_RAM (was INDTCMZ) (LV2: FX_BUFFER_MAX)
uint32_t fx_bufferMask = 0x7FFF;	// LV2: FX_BUFFER_SIZE (lxr_engine_set_rate())

