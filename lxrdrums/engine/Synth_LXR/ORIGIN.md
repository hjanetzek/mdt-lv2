# Origin of this copy

`engine/Synth_LXR/` is a copy of MicroDexed-touch's `third-party/Synth_LXR`
(src/, lxr/, LICENSE, NOTICE.md, README.md, library.json), last synced
(2026-12-15) with:

- repository: the cynthian port (MicroDexed-touch as the directory
  `MicroDexed-touch/` of the repository `cynthian`, branch `main`; its MDT
  history before 2026-12 is MDT's `useq` branch, the old commit ids map
  through the port's `port/MDT_COMMIT_MAP.txt`)
- commit: `848ac000` (2026-12-12)
- last commits touching `MicroDexed-touch/third-party/Synth_LXR`:
  `36692d63` ("One compile-time sample rate", 2026-12-01), `20d4f7a9`
  ("Synth_LXR: skip silent voices and silent blocks", 2026-11-26),
  `de8f687c` ("reset blown up filter states by their exponent bits",
  = `1ed8cce5` of the `useq` branch)

The first copy (eDrumSynth 0.0.1 .. 0.3.2) was taken from MicroDexed-touch
`useq` `1ed8cce5` (2026-11-26) = `de8f687c` in the cynthian repository.

## The sync of 2026-12-15 (eDrumSynth 0.4.0)

A three-way merge per file (`git merge-file`): base = `de8f687c`'s
`Synth_LXR`, ours = this copy (its `LV2:` changes and the sequencer
sources), theirs = `848ac000`'s. No conflicts. Taken:

- `20d4f7a9` (skip silent voices and silent blocks; `LXR_SKIP_SILENCE`,
  `config.h`, default 1): a voice whose amp EG has ended is not rendered
  (only its parameter smoothers run, `mixer_calcVoiceSilentBlock()`), and
  after a second of silent output, while every voice is silent, the
  decimators hold nothing, the FX bus has no tail (`FxBus_isSilent()`,
  `Delay.silentWrites`), the limiter has recovered and the DJ filter is
  off (`djFilter_isOff()`), a block runs only its control part
  (`mixer_calcControlBlock()`: EGs, LFOs, modulation, the ring modulator's
  carrier) and `lxr_engine_render_split()` returns 0 (`lxr_engine_render()`
  then adds nothing). Bit exact for the drum engine and every FX type
  (the test `silence_skip`: the engine built with `LXR_SKIP_SILENCE` 1 and
  0, the drum engine on all slots, every FX type, the DJ filter, the
  decimation, a parameter changed while skipping). The snare, cymbal and
  hi-hat engines' noise oscillators share one random generator, which a
  silent voice no longer advances: their noise differs (the same noise,
  other random numbers; the plugin's output with the noise voices then
  differs from 0.3.2's from the first block, 50 ms levels within 0.55 dB).
  The plugin's tests compare it with this engine, so they hold; built with
  `-DLXR_SKIP_SILENCE=0` the plugin is 0.3.2's bit for bit at 44.1 and
  48 kHz (checked: 16 renders, every FX type, both clocks).
- `36692d63` (one compile-time sample rate): `LXR_SAMPLE_RATE`
  (`lxr_engine.h`, `config.h`; `MDT_SAMPLE_RATE` sets it in MDT) for
  `REAL_FS`; default 44100 (no change in sound).
- `src/synth_lxr.cpp/.h` (the Teensy Audio object, not built here): taken as
  MDT has them (it transmits nothing while the engine is silent).

Left out: nothing of `Synth_LXR`; MDT's `sample_rate.h` is outside it (the
engine's default is 44100 without it).

The plugin builds only `src/lxr_engine.c` (with `-std=gnu17 -I lxr -I lxr/shim`);
`src/synth_lxr.cpp/.h` (the Teensy Audio object) and `library.json` are kept
for comparison with MDT and are not built.

## The sequencer (not in MicroDexed-touch)

For eDrumSynth 0.3.0 the LXR's own step sequencer was added from
OpenElixir-02 (https://github.com/tunefish777/openelixir-02, commit `383b012`,
version 1.2, the base of the engine sources), unchanged at first:

- `Core/Src/Soundengine/Sequencer/sequencer.c`, `clockSync.c`,
  `EuklidGenerator.c` and `Core/Inc/Soundengine/Sequencer/sequencer.h`,
  `clockSync.h`, `EuklidGenerator.h` -> `lxr/Soundengine/Sequencer/`
- `Core/Inc/Preset/SeqStep.h` -> `lxr/Preset/SeqStep.h`
- `Core/Src/Soundengine/DSPAudio/automationNode.c` ->
  `lxr/Soundengine/DSPAudio/` (the step automation: parameter locks)

The shim's stand-ins `lxr/shim/Soundengine/Sequencer/sequencer.h` and
`clockSync.h` are gone; `lxr/shim/lxr_glue.h` includes the real header.

`src/lxr_sequencer.c` (new, `src/lxr_sequencer.h`) compiles the four
sources as one unit, as `lxr_engine.c` does the engine's, and holds what
they use from the rest of the firmware (the front panel's selection, the
menu's and LEDs' state, MIDI out, the UART, the trigger outputs, the
project's kits: `lxr/shim/lxr_glue.h`, `ledHandler.h`, `buttonHandler.h`),
the clock (`seq_tick()`'s internal clock per engine block, counted in ticks
instead of the 4 kHz system tick), locating, the project (patterns, kits,
songs, globals: the LV2 state's chunk) and the front panel's edits (as the
LXR's `CortexParser.c`). Not taken: `MidiVoiceControl.c` (its note on is in
the glue: `slot_trigger()` through `lxr_engine_trigger()`, without MIDI out
and the front panel's LED pulse), `presetManager.c` (the kits in RAM are the
project's; no SD card), `seq_tick()` (compiled, not called), the MIDI clock
(`clockSync.c` compiled, not called: the host's transport instead).

`src/lxr_lz.c` (new in 0.5.0, `src/lxr_lz.h`): the LZ77 codec of the
project chunk (version 2: its payload compressed); the plugin's own code,
not from the firmware.

## Changes in this copy

Changes for the LV2 plugin are marked `LV2:` in the code and listed here, so
they can be carried back to MicroDexed-touch by hand.

- `lxr/Soundengine/Sequencer/sequencer.h`: `seq_patternSet` and
  `seq_songData` are macros for `(*seq_patternSetPtr)` and
  `(*seq_songDataPtr)`: the pattern set and the songs are the project's
  (`lxr_sequencer.c`), swapped as a whole when the LV2 state is restored. The
  declarations in the header and the definitions in `sequencer.c` (marked)
  are unchanged text that now declares and defines the pointers.
- `sequencer.c` `seq_setPendingPatternActive()`: a pattern switch does not
  copy the backup buffer back into the pattern left (the LXR discards
  unsaved edits there; the plugin has no pattern save, the project keeps
  the edits).
- `src/lxr_engine.c`: the sequencer is the one of `lxr/` now: no
  `seq_patternSet` of its own (it was empty), the tempo (`seq_getBpm()`,
  `lxr_engine_set_tempo()` through `seq_setBpm()`) and the track mutes
  (`seq_setMute()`, `lxr_engine_trigger()` asks `seq_isTrackMuted()`) are the
  sequencer's; `lxr_engine_init()` calls `lxr_seq_init()`; new
  `lxr_engine_trigger_count()`.
- The probabilities' random numbers: `lxr_sequencer.c` compiles
  `sequencer.c` with `GetRngValue` defined as its own seeded xorshift32 (a
  macro around the `#include`, the source unchanged), so the noise
  oscillators keep theirs and a render repeats.

### The sample rate as a run-time value (0.4.0)

`REAL_FS` is a variable: `lxr_engine_set_rate()` (before
`lxr_engine_init()`, which computes the rate's coefficients; 8..96 kHz;
`lxr_engine_get_rate()`), default `LXR_SAMPLE_RATE` (44100). Where the
LXR counts samples or engine blocks with steps tuned for 44.1 kHz, the
steps are scaled by `LXR_RATE_SCALE` (`config.h`: 44100 / rate, exactly 1
at 44.1 kHz, where every change leaves the arithmetic as it was: the
plugin at 44.1 kHz is bit exact with the engine before them). The
measurements per voice and feature: `lxrdrums/PLAN.md` §17,
`tests/rate_eval.c`.

- `config.h`: `REAL_FS` = `lxr_realFs`, `LXR_RATE_SCALE` = `lxr_rateScale`
  (defined in `src/lxr_engine.c`).
- `SlopeEg2.c` (amp EG, the snare's / cymbal's repeat): the attack and
  decay steps (per engine block) scaled; a step of 1 (instant) stays 1
  (`slopeEg2_rateStep()`; also `slopeEg2_calcDecay()`, the hi-hat's two
  decays).
- `Decay.c` (the pitch / mod EG): the decay step scaled; at trigger the EG
  starts the difference between half a 44.1 kHz block and half an engine
  block ahead (each block uses the value at its end: the sweep keeps its
  44.1 kHz timing).
- `snapEg.c/.h` (transient 0, "snap"): at other rates each engine block
  returns the 44.1 kHz steps averaged over its duration (new field `frac`):
  the same pitch integral (it lasts 2-10 blocks).
- `transientGenerator.c`: the playback step of the transient samples (44.1
  kHz data) scaled.
- `ResonantFilter.c`: the coefficient from the cutoff scaled to the rate
  (`SVF_rateFreq()`, limited to 0.49 of the rate below 44.1 kHz).
- `mixer.c`: the decimation's rate (below full rate) and the limiter's
  release per sample scaled.
- `FX/FxRamBuffer.c/.h`, `FxBus.c`: `FX_BUFFER_SIZE` (the delay line's
  mask) is `fx_bufferMask`, the power of two minus one that holds 0x7FFF
  samples of 44.1 kHz (0x7FFF at 44.1 kHz, 0xFFFF at 48 kHz, 0x1FFFF at 88.2
  / 96 kHz; the buffer has `FX_BUFFER_MAX` + 1 = 128 K entries (256 KB), cleared up
  to the mask); `Delay.h` `HI_MAX` (the longest delay) the LXR's 0x7FFF
  samples as time.
- `FX/Delay.c`: the tone filter's coefficient for the rate
  (`1 - (1 - a)^scale`).
- `FX/Distortion.c`: the tone control and the RAT's fixed one pole filters
  and slew limit for the rate (`dist_rateCoff()`, `dist_rateInit()`;
  unchanged at 44.1 kHz).
- `src/lxr_sequencer.c`: the clock's ticks per engine block from the rate.

Sound change (not in the LXR firmware): `FX/Distortion.c`'s RAT feedback
(FX P2) is limited to feedback x op-amp gain <= 24, half the loop gain at
which the RAT becomes a free running oscillator (~48 with the tone open):
stock, drive 64 with feedback 8 of 127 already drones at 0.6-1.4 kHz,
-4 dBFS, until the parameters change (marked `LV2:`).

Not scaled (inaudible or not rate dependent in effect): the parameter
smoothers' per-sample coefficients (fader, mixer page, drive: a few ms),
the dither's noise shaping, the oscillators' band-limited table choice
(more headroom above 44.1 kHz). Rate-dependent by nature: aliasing (the
noise oscillators' sample-and-hold and high oscillators alias less above
44.1 kHz).
