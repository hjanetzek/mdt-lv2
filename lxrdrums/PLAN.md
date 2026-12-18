# lxrdrums: MDT's LXR drum engine as an LV2 plugin for Zynthian

Goal: MicroDexed-touch's synthesized drums (the LXR / OpenElixir-02 drum
engine, `MicroDexed-touch/third-party/Synth_LXR`) as an LV2 instrument for
Zynthian on a low-spec 32-bit ARM device: postmarketOS / nura "armv7"
(ARMv7-A, hard float, musl, NEON; test device Samsung Galaxy S III Neo,
Cortex-A7). Zynthian shows its controls in pages and its envelope and filter
widgets for them. This is the first MDT synth as LV2; the others follow the
same pattern (§10).

Status: steps 1-4 implemented (2026-11-22; notes: §11). Implementation: §9.
v2 (0.1.0, §13) implemented on the desktop 2026-11-25 (notes: §14); armv7
build and phone check open. 0.2.0: §15. 0.3.0 (the LXR's sequencer in the
plugin, desktop-tested 2026-11-28): `SEQUENCER_PLAN.md`. 0.4.0 (2026-12-15,
desktop-tested): the engine synced with MDT (silence skipping) and at the
host's rate (§17; decision 3 revised). 0.4.1: zynthian's package catalog
(§18). 0.5.0: the project state compressed (§19).

## 1. Facts this plan rests on

**The engine** (`Synth_LXR/src/lxr_engine.h`, README there):
- Plain C, one translation unit (`lxr_engine.c` includes the firmware
  sources; `-std=gnu17 -I lxr -I lxr/shim`). The HAL shim has C versions of
  the Cortex-M instructions, so it builds anywhere (the desktop build and
  AddressSanitizer / UBSan already run it).
- Global state: **one engine per process**.
- Renders 64-frame blocks of int16 stereo (`lxr_engine_render()`), **fixed
  44.1 kHz** (`REAL_FS`; envelope, LFO and transient-sample rates are per
  sample, not only the 14 formulas that use `REAL_FS`).
- 7 tracks (bass drum, tom 1, tom 2, snare, cymbal, closed and open hi-hat),
  6 voice slots with an engine each (stock: drum, drum, drum, snare, cymbal,
  hi-hat), 247 kit parameters of 0..127 (`lxr_engine_set_parameter()`), plus
  globals (morph 248, and 266, 267, 302: DJ filter, limiter).
- Parameter info from the LXR's menu tables: names (long, short, category),
  ranges, kind (number, signed, switch, text with value names), and the voice
  pages: 7 pages (the slots, page 7 = open hi-hat) × 8 sub pages of up to 8
  parameters, following the slots' engines. With the stock engines the sub
  pages are: 0 oscillator, 1 amp EG ("Veloc EG": attack, decay, slope), 2 mod
  EG / pitch mod / velocity, 3 FM (drums) or mod oscillators (cymbal,
  hi-hat; empty for the snare), 4 transient, 5 filter (frequency, resonance,
  type, drive), 6 LFO, 7 voice (volume, pan, sample rate, drive, audio out).
  Page 7 shares the hi-hat's parameters except its own decay (61).
- FX bus parameters 234..245, its page depends on the FX type
  (`lxr_engine_fx_param()`). Parameters without a name (5, 97, 98, 127,
  221..227, 246, 247, 249..) are not exposed.

**Zynthian** (zynthian-ui fork, `zyngine/zynthian_lv2.py`,
`zynthian_engine_jalv.py`, `zyngui/zynthian_widget_*.py`; its own guide:
`zynthian-ui/.claude/skills/zynthian-lv2-plugin/`, `docs/zynthian-widgets.md`):
- Discovery with lilv, one `jalv` process per plugin instance (so the
  engine's global state is fine), controlled over stdin (`symbol=value`).
- Engine key `"JV/" + doap:name`: **the name is API.** Port symbols are API
  too (presets, snapshots, MIDI learn store them).
- Type: `lv2:InstrumentPlugin` → MIDI Synth. Category from the LV2 class
  ("Synth"); "Percussion" only via `engine_config.json` defaults. New plugins
  are added disabled.
- Pages: controllers sorted by `lv2:displayPriority` (group priority ×
  1000000 + port priority; the group's only when above 0), descending,
  bucketed by `pg:group` in the order of each group's first controller
  (the group needs an `lv2:symbol` and `lv2:name`), 4 per page ("Name 1",
  "Name 2" when a group has more than 4). Ungrouped controls go to
  "Params". (`zynthian_engine_jalv.py` `get_lv2_controllers_dict`,
  `zynthian_engine.py` `generate_ctrl_screens`; the same in all branches.)
- Widgets come from `lv2:designation` on **plain float** ports (no
  `lv2:integer`, no scale points, not toggled):
  - envelope: `param:attack`, `param:decay`, `param:sustain`,
    `param:release` (...): the widget draws the page's group, value /
    range, so **minimum 0**;
  - filter: `param:cutoffFrequency`, `param:resonance`: always a low-pass
    curve, cutoff mapped linearly from the port range onto 20 Hz..20 kHz
    log, so a 0..127 "perceptual" cutoff displays right.
- MIDI: only the first MIDI input is connected; only the first two audio
  outputs are routed. By default only CC 64/66/67/69 reach the plugin;
  controls are MIDI-learned onto ports by zynthian.

**nura** (nura-builds, branch `main`; answers from the device-testing
session):
- Recipe `aports/lv2/edrumsynth-lv2/APKBUILD`, CMake like `artyfx-lv2`,
  `arch="all"`, installs `/usr/lib/lv2/<bundle>.lv2`; listed in
  `sets/plugins.sh` `PACKAGES_armv7`.
- Built by pmbootstrap in its armv7 chroot inside the x86_64 builder VM
  (`localhost:2240`, user `user`; `tools/s3ve3g-builder.sh build --arch
  armv7 edrumsynth-lv2`, `... fetch`). The VM and the phone are shared with
  the device-testing session: coordinate.
- Flags come from the build (`-mfpu=neon-vfpv4 -mtune=cortex-a7`, and for
  the plugins set `-O3 -funsafe-math-optimizations`); the recipe and the
  CMake files set no ARM flags.
- On the phone JACK runs at **48 kHz, 960 frames** per period.
- Cortex-A7 / musl costs: libm calls are real calls (no `expf`, `floorf`,
  ... per sample), no allocations or large memsets in `run()`, even work
  per period.
- Testing on the phone: `lv2bench` with `LV2_PATH` limited to the bundle,
  device-testing's `synthbench.py` (µs per sample via jalv on a dummy JACK
  server). Install: copy the `.apk`, `sudo apk add ./x.apk`.

## 2. Decisions

1. **Plain LV2 in C**, no DPF, no plugin GUI: Zynthian shows the controls;
   desktop hosts use their generic UIs. DPF would generate the TTL by running
   the plugin at build time, i.e. under qemu on armv7, and adds C++ and a
   GUI library for nothing here.
2. **Self-contained: the engine is copied in.** `lv2/` will become its own
   git repository, so it doesn't build from the MicroDexed-touch submodule
   and nobody works in MDT for it. `MicroDexed-touch/third-party/Synth_LXR`
   (src, lxr, LICENSE, NOTICE.md, README.md) is copied to
   `lv2/lxrdrums/engine/Synth_LXR/` unchanged, with `ORIGIN.md` naming the
   MicroDexed-touch commit it came from. Changes the plugin needs in the
   engine are made in the copy, marked `LV2:` and listed in `ORIGIN.md`, so
   they can be carried back to MDT by hand later. (Code shared by several
   plugins later moves to `lv2/common/`.)
3. **The engine runs at 44.1 kHz; the plugin resamples** to the host rate
   (bypassed at 44100). Running the engine at the host rate would mean
   changing every per-sample rate in the firmware (envelopes, LFOs, the
   transient samples' playback), a fork of its sound; a resampler keeps the
   sound exact. A fixed-ratio polyphase FIR (44100 → 48000 = 147:160, and a
   general fractional one for other rates) costs a few MAC per output sample
   and is NEON friendly. Revisit only if the phone measurement says so.
   **Revised in 0.4.0 (§17)**: the engine's rate is a run-time value and
   the per-sample / per-block steps follow it (`LV2:` changes): the
   engine runs at the host's rate from 44.1 to 96 kHz with the measured
   sound of 44.1 kHz; the resampler stays for other rates.
4. **Stock engines in v1, no engine selection.** The ports are static, but
   an engine change changes what the slot's engine-specific parameters mean
   (and resets them). v1 exposes the stock-engine parameters with their
   stock names. Later: engine ports with neutral names, or one plugin URI per
   engine layout (§10).
5. **Ports for every exposed parameter, generated.** A generator program
   links `lxr_engine.c` and writes the TTL from the menu tables; the
   generated TTL is committed (cross builds don't run it), and a test
   regenerates and diffs it. Port symbols are frozen once released.
   - Mapping: number → float 0..max; signed → float min-center..max-center
     (converted back in the plugin); switch → `lv2:toggled`; text →
     `lv2:integer` + `lv2:enumeration` with scale points from
     `lxr_engine_param_text()` (also the 229 modulation targets).
   - Widget ports stay plain float: amp EG attack → `param:attack`, decay →
     `param:decay`; filter frequency → `param:cutoffFrequency`, resonance →
     `param:resonance`. The filter widget always draws a low-pass, also for
     the LXR's other filter types (accepted).
   - The plugin rounds the floats to the engine's integers and calls the
     setter only when a port's value changed.
6. **Groups = the voice sub pages**, one `pg:group` per voice and sub page
   ("Bass Drum Osc", "Bass Drum Amp EG", "Bass Drum Filter", ...), shared
   parameters once (page 7's open-hi-hat decay goes into the hi-hat's amp EG
   group, plain, as "Decay Open"). Order by `lv2:displayPriority`: voices in
   track order; within a voice: voice (volume, pan, ...), oscillator, amp
   EG, filter, transient, FM / mod osc, mod EG / velocity, LFO. Then the FX
   bus group and a global group (DJ filter, limiter). Morph is left out in
   v1 (it needs a second kit as state). (Since 0.5.1 the order is the
   zynthian widget's, generated from its layout: §20.)
7. **MIDI in, one stereo out.** An atom MIDI input first, then a stereo
   output group (`pg:mainOutput`), `lxr_engine_render()` (both mixes). LO /
   HI outputs later (Zynthian routes only the first two anyway).
8. **Note map: General MIDI drums**, notes trigger tracks at the tuned pitch
   (`LXR_ENGINE_NOTE`, velocity passed): 35/36 bass drum, 45/47/48/50 tom 1,
   41/43 tom 2, 38/40/37/39 snare, 49/57/51/52/55/59 cymbal, 42/44 closed
   hi-hat, 46 open hi-hat. Note-offs are ignored. Chromatic playing and a
   note map control later.
9. **No MIDI CC to the engine in v1**: the LXR's CC n = parameter n-1 would
   collide with what Zynthian passes (64 sustain → parameter 63, ...).
   Zynthian MIDI-learns the ports instead. Tempo for the LFO clock sync from
   the host (`time:Position` via the atom input) if the host sends it, else
   120.
10. **One instance per process**: a second `instantiate()` in the same
    process fails (returns NULL, logs why). jalv / Zynthian run one per
    process.
11. **Identity** (name decided 2026-11-22): `doap:name` **"eDrumSynth"**
    (the Zynthian engine key `JV/eDrumSynth`: don't change it), symbol
    `edrumsynth`: bundle `edrumsynth.lv2`, binary `edrumsynth.so`, URI
    `https://github.com/hjanetzek/mdt-lv2/edrumsynth`, package
    `edrumsynth-lv2`; GPL-3.0-only (the engine's licence, with its NOTICE;
    no "LXR" in names, it is an Erica Synths trademark). The source
    directory stays `lv2/lxrdrums` for now.
12. **Packaging source**: one archive. Until `lv2/` has its own repository,
    a local tarball (`tools/mktarball.sh`) for builds in the builder VM;
    then the recipe downloads that repository's archive at a commit. Where
    and when it is published is the user's call.
13. **Zynthian enabling**: an `engine_config.json` default entry
    (`"JV/<name>"`, `ENABLED`, `CAT: "Percussion"`) where nura ships
    zynthian-sys' defaults; prepared as a commit, not pushed.

## 3. Layout

```
lv2/lxrdrums/
  PLAN.md            this file
  README.md          what it is, build, test, install
  CMakeLists.txt     plugin, generator, tests
  src/lxrdrums.c     the LV2 plugin (instantiate, connect_port, run, ...)
  src/resampler.c/h  44.1 kHz → host rate
  src/notemap.h      GM note → track
  engine/Synth_LXR/  copy of MDT's third-party/Synth_LXR (ORIGIN.md: commit, changes)
  tools/gen_ttl.c    writes lxrdrums.ttl and manifest.ttl from the engine tables
  tools/mktarball.sh source tarball for the recipe
  edrumsynth.lv2/    manifest.ttl, edrumsynth.ttl (generated, committed)
  tests/             render test host, TTL check, resampler test
```

## 4. The plugin

- `instantiate`: refuse a second instance; require `urid:map` (MIDI and
  time URIDs); `lxr_engine_init()`, init kit; resampler for the host rate;
  all buffers allocated here (FIFO of engine frames, resampler history).
- `run(n)`:
  1. Control ports: for each, if the value changed, convert (round, signed
     offset) and `lxr_engine_set_parameter()`.
  2. Atom input in time order: split `n` at event frames; note-ons →
     `lxr_engine_trigger()`; `time:Position` → `lxr_engine_set_tempo()`.
     Events take effect at their frame, rounded to the engine's 64-frame
     grid at 44.1 kHz (1.45 ms; the LXR itself triggers per 64-frame block).
  3. Audio: keep a FIFO of rendered 44.1 kHz frames; render engine blocks as
     the resampler needs input; int16 → float (× 1/32768); resample into the
     outputs. At 48 kHz / 960 frames that is 13 or 14 engine blocks per
     period: even work.
- No allocations, no locks, no libm per sample in `run()`; denormals are not
  an issue (int16 engine output; the resampler is FIR).
- Latency: the FIFO's and the FIR's, reported via a `lv2:reportsLatency`
  output port only if hosts need it (instruments usually don't).

## 5. TTL generation

`tools/gen_ttl.c` (a desktop program) walks the voice pages with the stock
engines, then the FX bus and globals, and writes:
- groups with `lv2:symbol`, `lv2:name`, `lv2:displayPriority`;
- ports with symbol, name (long name; the group gives the voice and
  category), range, default (the init kit's value), type and scale points,
  designation, `pg:group`, `lv2:displayPriority` (descending in page order,
  so the pages show the LXR's order; since 0.5.1 the widget's: §20);
- symbols `<voice>_<category>_<name>` in `[a-z0-9_]`, e.g. `bd_osc_coarse`,
  `hh_ampeg_decay_open`; unique; frozen in a table the test checks.

The plugin uses the same tables at run time (port index → parameter number,
conversion), from a header the generator also writes (`src/ports.h`), so the
TTL and the binary can't disagree.

## 6. Tests

On the desktop (x86_64), all in `ctest`:
- `lv2lint` and `sord_validate` on the bundle, clean (or with documented
  waivers).
- TTL check: regenerate, diff against the committed files.
- Render test host (dlopen + `lv2_descriptor`, a minimal `urid:map`, no
  lilv): at 44.1 kHz the plugin's output equals `lxr_engine_render()` driven
  directly with the same triggers and parameters (bit exact after the int16
  → float scale); at 48 kHz: no NaN or clipping storm, the bass drum's pitch
  within 1 % of the 44.1 kHz render, block sizes 1, 64, 480, 960, 4096 and
  odd ones give the same signal.
- Resampler test: a 1 kHz sine through 44.1 → 48 kHz: frequency right,
  aliasing / noise below -80 dB.
- jalv only with the user's OK (it creates a client on the user's JACK).

On the phone (with the device-testing session's coordination): `lv2bench`
and `synthbench.py` (µs per sample at 48 kHz / 960); listen in Zynthian;
pages and widgets on screen.

## 7. Packaging

- `nura-builds` (a worktree on a new branch from `main`, not pushed without
  the user's OK): `aports/lv2/edrumsynth-lv2/APKBUILD` (one archive source,
  `cmake -B build -G Ninja -DCMAKE_BUILD_TYPE=None -DCMAKE_INSTALL_PREFIX=/usr`,
  `options="!check"` or ctest without the lint tools), and
  `sets/plugins.sh` `PACKAGES_armv7`.
- Build in the builder VM from the local tarball (`tools/mktarball.sh`)
  until `lv2/` is published.
- The `engine_config.json` entry (§2.13).

## 8. Steps

1. Copy the engine (`engine/Synth_LXR`, `ORIGIN.md`); generator and TTL
   (stock engines), `ports.h`; lint clean.
2. Plugin at 44.1 kHz: MIDI notes, control ports, render; render test bit
   exact.
3. Resampler; 48 kHz tests; block size tests.
4. README; commit (parent repo).
5. Local tarball, APKBUILD, armv7 build in the builder VM (coordinated);
   commit on the nura-builds branch.
6. Phone: install, benchmark, Zynthian pages and widgets (coordinated with
   device-testing and the user).
7. `lv2/` published (§2.12): final recipe,
   engine_config entry, push with the user's OK.

## 9. Implementation

By an agent, steps 1-5 (desktop and the VM build); steps 6-7 with the user
and the device-testing session. Rules: CLAUDE.md (commit per milestone, no
pushes); nothing changes in `MicroDexed-touch/`: engine changes go into the
copy (`LV2:` marks, listed in `ORIGIN.md`), as separate commits, and are
reported. Everything under `lv2/` builds without anything outside it.

## 10. Later

- Presets: MDT's synth kit banks and LXR `.snd` kits as LV2 presets (a
  generator that loads each kit and writes `pset:Preset` values per symbol).
- Engine selection (decision 4), morph (second kit as LV2 state), LO / HI
  outputs, note map control, chromatic mode, LXR CC/NRPN option.
- A zyngui widget (pads with trigger counts, `lxr_engine_status()`).
- The other MDT synths (Dexed instances, MicroSynth, Braids, ePiano,
  MultiSample, Trio / Analog, granular) the same way, copied into `lv2/`:
  their engines need separating from the Teensy Audio objects in the copy,
  one plan each.

## 11. Implementation notes (steps 1-4, 2026-11-22)

Where the implementation differs from or settles the plan:

- File names follow the plugin's name: `src/edrumsynth.c` (not
  `src/lxrdrums.c`), `edrumsynth.lv2/edrumsynth.ttl`.
- `lv2:displayPriority` is written in the lv2core namespace, as Zynthian
  reads it (`world.ns.lv2.displayPriority`); the spec's property is
  `port-props:displayPriority`. The validators get it declared by
  `../common/zynthian-schema.ttl` (not installed): the documented waiver.
- Port symbols and names come from a naming table in `gen_ttl.c` (by group,
  the engine's category and long name), not from the engine's 8-character
  display names ("Frequncy", "Resnance"); unknown parameters stop the
  generator. Duplicates in a group are numbered (`cy_modosc_wave1/2`).
- Group names: "<Voice> Mix / Osc / Amp EG / Filter / Transient / FM or
  Mod Osc / Mod / LFO" (sub page 7 is "Mix", sub page 2 "Mod"); the snare
  has no FM group (its sub page 3 is empty). Groups also carry
  `param:EnvelopeControls` / `FilterControls` / `OscillatorControls`.
- Non-widget number ports are `lv2:integer` (integer steps in Zynthian and
  for MIDI learn); widget ports stay plain floats.
- FX bus: all its parameters as static ports (11; the reverb type, a single
  value, is left out); P1-P4 are "FX Param 1-4" with an `rdfs:comment` for
  their meaning per FX type. Master: DJ filter, DJ resonance, limiter.
  `PAR_VOICE_DECIMATION_ALL` (114) is not exposed (it is on no page; it
  stays a modulation target, "All Sample Rate").
- Modulation destination labels: "<voice> <group> <name>" from the ports
  ("BD Osc Coarse"), not the engine's "1 coa".
- The plugin runs the engine in `LXR_SPLIT_KIT` mode: the kit's audio
  outputs (St1, St2, L1/R1, L2/R2, FX) count; both mixes are summed to the
  one stereo output.
- Event timing: triggers start at the next engine block not yet rendered
  (the engine renders when the output needs frames, so at 44.1 kHz that is
  block ceil(frame / 64); with the resampler up to its 24-frame lookahead
  later). Control ports are read at the start of `run()`.
- Resampler: 48 taps per phase, Kaiser beta 9; exact polyphase up to 1024
  phases, else 256 interpolated phases; measured rest (aliasing, images,
  noise) about -100 dB at 1 kHz, gain flat to 0.0001 dB up to 16 kHz.
- The render test runs each render in a forked child (the engine is global;
  a fresh process starts it the same way), so no engine change was needed.
  The engine copy is unchanged (`engine/Synth_LXR/ORIGIN.md`).
- The engine itself calls `fmaf` per sample in its filters, `sqrtf` per
  sample in some pan paths (depending on its config), and `powf` / `tanf` /
  `expf` when parameters change or voices trigger. With `-mfpu=neon-vfpv4`
  GCC inlines `fmaf` (VFPv4 has FMA) and `sqrtf` (VSQRT); on x86_64 without
  `-mfma` `fmaf` is a libm call. To check in the armv7 build's disassembly
  and on the device (steps 5, 6).

## 12. Measurements on the phone (2026-11-23)

Step 5 and 6, armv7 package (mdt-lv2 fc5053e, nura plugins set flags:
`-mfpu=neon-vfpv4 -mtune=cortex-a7 -O3 -funsafe-math-optimizations`), Galaxy
S III Neo (Cortex-A7, 1.19 GHz, performance governor), 48 kHz, 960-frame
periods, measured by the device-testing session:
- lv2bench (no MIDI): 2.27-2.35 µs per sample.
- synthbench idle: 2.39 µs/sample (11.5 % of a core); all 7 voices
  retriggered every 16th / 32nd: 2.44-2.47 µs/sample (11.7-11.9 %). About
  2.3-2.4 ms per 20 ms period. Idle costs as much as playing: the LXR
  engine computes every voice all the time.
- perf (dense pattern, idle nearly the same): `mixer_calcNextSampleBlock`
  32.8 %, `SVF_calcBlockZDF` 23.4 %, the resampler `eds_rs_process` 13.4 %,
  `calcNextOscSampleBlock` 9.7 %, `calcNextOscSampleFmBlock` 7.3 %,
  `mixer_limitBlock` 2.9 %, `lxr_engine_render_split` 2.1 %, memset 1 %,
  `FxBus_process` 0.7 %. libm: only `exp` at 0.05 % (the imported expf,
  powf, tanf, ... run on parameter changes, not per sample).
- No crashes, xruns or denormal slowdowns.
- In the armv7 binary `fmaf` and `sqrtf` are inlined (`vfma`, `vsqrt`;
  `sqrtf` stays imported as GCC's errno fallback).

Possible gains (engine changes in the copy, `LV2:` marks), if needed:
skip voices whose amplitude envelope has finished (the biggest: idle is
most of the time); per-block instead of per-sample work in the mixer (pan,
gain, conversions); the ZDF SVF's coefficients per block; the resampler
with fewer taps (48 → 32). Running the engine at 48 kHz would save the
resampler but changes the sound (decision 3).

## 13. v2: engines per slot, MIDI channel modes, kit presets (planned 2026-11-25)

MDT lets every voice slot run any of the four engines (drum, snare,
cymbal, hi-hat); v1 has the stock engines only (decision 4). And MDT plays
the synth drums chromatically as an instrument besides the kit. v2 adds
both, plus kit presets. Version 0.1.0; port symbols change (§13.4), which
is acceptable now (0.0.x, no presets or users depending on them yet).

### 13.1 Facts

- Switching a slot's engine (`lxr_engine_set_engine()`) keeps the slot's
  parameter numbers; about 6 of its roughly 35 parameters change meaning,
  and the engine resets the slot's parameters to the engine's defaults.
  Slot 1 (`lxr_engine_page_param()` per engine):

  | Parameter | drum | snare | cymbal | hi-hat |
  |---|---|---|---|---|
  | 82 | FM Amount | Noise/Osc Mix | Mod Osc Gain 1 | Mod Osc Gain 1 |
  | 83 | FM Frequency | Noise Frequency | Mod Osc Freq 1 | Mod Osc Freq 1 |
  | 74 | Pitch Mod Amount | Pitch Mod Amount | Mod Osc Freq 2 | Mod Osc Freq 2 |
  | 78 | Mod EG Slope | Mod EG Slope | Mod Osc Gain 2 | Mod Osc Gain 2 |
  | 70 | Mod EG Decay | Mod EG Decay | Osc Waveform 3 | Osc Waveform 3 |
  | 20 | FM Waveform | - | Osc Waveform 2 | Osc Waveform 2 |
  | 134 | Osc Mode | EG Repeat Count | EG Repeat Count | - |

  The other slots use their own parameter numbers the same way (each slot
  has its own set, e.g. slot 2: 84, 85, 75, 79, 71, 21, 135).
  Oscillator (coarse, fine, waveform, pulse width), amp EG (attack, decay,
  slope), velocity (destination, amount, volume mod), transient, filter,
  LFO and mix are the same for every engine.
- LV2 ports are static (names, ranges, groups in the TTL), and a plugin
  can't change its input ports' values (the host owns them).
- LV2 MIDI input carries all 16 channels. Zynthian passes one channel per
  chain by default (the chain's MIDI channel, filtered, not translated);
  with the chain's "ALL MIDI CHANNELS" setting (`zmop_set_midi_chan_all()`,
  "Multitimbral or unfiltered control of the engine") all channels pass
  unchanged. The plugin can't see which.
- `lxr_engine_trigger(track, velocity, note)` plays a track at a pitch
  (`LXR_ENGINE_NOTE` 60 = its tuned pitch); MDT plays a voice chromatically
  as instrument 10.
- MDT's synth kits: LXR `.snd` files (8-byte name, 247 parameters,
  OpenElixir-02's engine block if any), banks as folders under
  `/SYNTHKITS` (`port/tools/synthkits.py`); not in git (their licences), so
  none are shipped.

### 13.2 Engines per slot

- One engine selector port per slot (enumeration Drum / Snare / Cymbal /
  Hi-hat, default the stock engine), in the slot's Mix group or its own
  "Engine" group at the top of the voice.
- Shared parameters: ports as in v1.
- Engine-specific parameters: one group per slot and engine family, the
  plugin sends only the active engine's group to the engine:
  - "<Voice> Mod EG" (drum and snare engines: Mod EG decay, slope, pitch
    mod amount);
  - "<Voice> FM" (drum: FM amount, frequency, waveform, osc mode);
  - "<Voice> Noise" (snare: noise frequency, noise/osc mix, EG repeat);
  - "<Voice> Mod Osc" (cymbal and hi-hat: freq 1 / 2, gain 1 / 2,
    waveforms 2 / 3, EG repeat for the cymbal).
  Velocity (destination, amount, volume mod) becomes its own group (it
  was in "Mod" with the mod EG).
  Group names say which engines they apply to where it isn't obvious
  ("BD Noise (snare engine)").
- Engine change in `run()`: `lxr_engine_set_engine()` (which resets the
  slot in the engine), then all of the slot's port values (shared and the
  active engine's group) are sent again, so the ports win. Engine defaults
  are therefore not loaded by an engine switch; kit presets provide
  sensible values (§13.4).
- Modulation targets (velocity / LFO destination enumerations): the
  engine-specific targets get labels covering the engine families (e.g.
  "BD FM Amt / Noise Mix / Mod Gain 1"), or neutral ones; decide in the
  implementation and document.
- Open hi-hat (track 7, note 46) is the second trigger of slot 6; check
  and document what it does when slot 6 runs another engine (keep it
  working as the LXR does, or silence it).
- Pages grow from 70 to roughly 85-90.

### 13.3 MIDI channel modes

A "MIDI Mode" port (enumeration, in the Master group):
- Kit (default): every note on every channel uses the GM drum map, as v1.
  Right for a Zynthian chain on one channel.
- Multi: channel 10 plays the GM kit; channels 1-7 play tracks 1-7
  chromatically (note 60 = the tuned pitch, velocity as usual, note-offs
  ignored as on the kit). For a chain set to all MIDI channels. Other
  channels are ignored.

### 13.4 Kit presets

- Factory presets shipped in the bundle: only ones made here (no third
  party kits): the init kit ("Init"), and one or two kits showing other
  engine layouts (e.g. all-drum, two snares), with sensible engine-specific
  values.
- `tools/snd2lv2.c` (or `.py`): converts LXR / MDT `.snd` kits (a folder
  or a whole `/SYNTHKITS` tree, one bank per folder) into an LV2 presets
  bundle (`pset:Preset` with the port values and the engine selectors,
  `pset:Bank` per folder, `lv2:appliesTo` the plugin URI) that the user
  installs (e.g. `~/.lv2/` or Zynthian's presets directory). It decodes the
  engine block with `lxr_engine_decode_engines()` and maps parameters to
  the right engine group's ports. Test: a kit converted and loaded renders
  the same as the engine loaded with the kit directly.
- Port symbols: shared parameters keep their v1 symbols where possible; the
  engine-specific ones get new symbols per engine group; the frozen symbol
  list is updated once and frozen again for 0.1.0.

### 13.5 Tests

On top of v1's: engine switching per slot (each engine on each slot renders
like the engine set up directly with that engine and the same values); the
inactive engine groups have no effect; Multi mode (channel 10 = kit, 1-7 =
tracks at pitch: a note 12 above sounds an octave higher), Kit mode ignores
channels; the converter round trip; lint, regenerate-and-diff, frozen
symbols, block-size independence as before. Then the armv7 build and the
phone check as in steps 5-6 (coordinated with the device-testing session).

## 14. Implementation notes for v2 (0.1.0, 2026-11-25)

Where the implementation settles or differs from §13:

- **Ports derived from the engine**: `gen_ttl` sets every engine on every
  slot (`lxr_engine_set_engine()`) and reads the slot's pages
  (`lxr_engine_page_param()`, slot 6 with page 7). A parameter with the same
  name, kind, range and place for all four engines is shared (one port per
  voice, as in v1); the others are the engine specific ones (exactly the
  engine's `slot_rolePar`, 7 per slot) and get a port per engine group and
  name; the generator stops unless every parameter of every engine on every
  slot has exactly one port sent for that engine. §13.1's table holds for
  all slots, each with its own parameter numbers (`gen_ttl --engines`):

  | Slot | role 0 | 1 | 2 | 3 | 4 | 5 | 6 |
  |---|---|---|---|---|---|---|---|
  | 1 BD | 20 | 70 | 74 | 78 | 82 | 83 | 134 |
  | 2 T1 | 21 | 71 | 75 | 79 | 84 | 85 | 135 |
  | 3 T2 | 22 | 72 | 76 | 80 | 86 | 87 | 136 |
  | 4 SD | 223 | 73 | 77 | 81 | 28 | 27 | 68 |
  | 5 CY | 23 | 24 | 30 | 32 | 31 | 29 | 69 |
  | 6 HH | 25 | 26 | 34 | 36 | 35 | 33 | 224 |
  | drum | FM wave | mod EG decay | pitch mod | mod EG slope | FM amount | FM freq | FM mode |
  | snare | - | mod EG decay | pitch mod | mod EG slope | noise mix | noise freq | repeat |
  | cymbal | mod wave 1 | mod wave 2 | mod freq 2 | mod gain 2 | mod gain 1 | mod freq 1 | repeat |
  | hi-hat | mod wave 1 | mod wave 2 | mod freq 2 | mod gain 2 | mod gain 1 | mod freq 1 | - |

  (223, 224: "unused" parameters of the stock firmware, used by OpenElixir-02
  for the snare and hi-hat slots' roles 0 and 6.) Kinds differ per engine
  (FM freq and mod osc freqs signed around 60, noise freq 0..127; waveforms
  0..5; FM mode a menu, repeat 0..127), each port has its engine's.
- **Groups**: per voice Mix (the engine selector first), Osc, Amp EG,
  Filter, Transient, Mod EG (Drum/Snare), FM (Drum), Noise (Snare), Mod Osc
  (Cym/HH), Velocity, LFO; the engine groups in this fixed order on every
  voice, their names carrying the engines. The repeat (role 6) is the snare
  engine's in Noise and the cymbal engine's in Mod Osc: two ports for one
  parameter, each sent only for its engine. The snare's noise controls and
  the snare's and cymbal's repeat moved out of Osc / Amp EG into the engine
  groups. 305 controls, 68 groups, 89 pages (v1: 235, 49, 70).
- **Engine selector placement**: in the Mix group (no own group: it would
  add 6 one-control pages).
- **Defaults of the engine groups**: the engine's own values: for the
  slot's stock engine the init kit's; for another engine the values
  `lxr_engine_set_engine()` gives (the engine's stock slot in the init kit)
  for the group's first engine (Mod EG on the cymbal / hi-hat slots: the
  drum engine's; Mod Osc on the drum / snare slots: the cymbal's, gains 0).
- **Engine switch in `run()`**: the engine selectors first; on a change
  `lxr_engine_set_engine()`, then the port cache is reloaded from the
  engine (`lxr_engine_get_parameter()` for every port) and the normal
  changed-value pass sends every port of the active engines that differs:
  the slot's own parameters and also the other slots' modulation targets
  the engine turned off (`kitEngines_turnOffRoleModulation()`), targets last.
  Equivalent to resending all of the slot's ports (equal values are already
  in the engine), and cheaper. The test's reference does the same against
  the engine directly. Switching costs one `applyMorph()` (all 247
  parameters resent by the engine): a user action, not per period.
- **Modulation target labels**: an engine specific parameter is labelled
  with what it is in each engine group, in group order, duplicates once:
  "BD FM Amount / Noise Mix / Mod Gain 1", "BD FM Mode / Repeat" (decided
  over neutral "role" names: Zynthian shows the label alone).
- **Track 7 (open hi-hat) with another engine on slot 6**: kept working as
  the engine does: `slot_trigger()` retriggers slot 6's voice with that
  engine's trigger and sets its amp decay to decay B (`hh_ampeg_decay_open`,
  shared by all engines); only the hi-hat engine also gets `isOpen`. So with
  any engine notes 42 and 46 are one voice with two decays, choking each
  other. Covered by the engine tests (slot 6 plays tracks 6 and 7).
- **MIDI Mode** in the Master group; Multi: channels 1-7 -> tracks 1-7 with
  the note as pitch (`lxr_engine_trigger()`'s note), channel 10 the GM map,
  others ignored.
- **Added**: `master_sample_rate` (parameter 114, the LXR's overall
  "sample rate" of the performance page): in kits, so kit presets carry it
  (v1 left it out). Mod target label "All Sample Rate" as before.
- **Kit presets** set the kit ports: the engine selectors, every parameter
  port below 247 (inactive engine groups at their defaults), not the
  globals (DJ filter, reso, limiter, MIDI mode). Factory presets Init, Two
  Snares (tom 2 as a clap with the snare engine), All Drums (every slot the
  drum engine), built by `gen_ttl` from the engine (init kit, engines
  switched, settings) and checked by the `presets` test. Not listened to:
  the values are chosen from the parameters' meaning; to be checked by ear.
- **Port map**: `tools/edrumsynth_ports.json`, written by `gen_ttl`,
  compared by `ttl_regenerate` (requested for the LXR project converter,
  `CONVERTER_PLAN.md`): per port symbol, index, parameter (null for the
  selectors and MIDI mode), slot, engines, port range, offset (engine value
  = port value + offset), default, kind, target, kit, the init kit's value;
  the slots with their engine selector symbols; the MIDI mode port; the
  unmapped kit parameters (0, 5, 97, 98, 127, 221, 222, 225-227, 244, 246:
  unused).
- **Converter in Python** (`tools/snd2lv2.py`, not C): no build needed by
  users, and it shares the port map with the project converter. It doesn't
  run the engine; it reproduces `lxr_engine_load_kit_engines()`: the engine
  block decoded as `kitEngines_decode()`, values out of a port's range keep
  the init kit's (the engine ignores them), missing parameters of short
  (older LXR) kits are 0. One preset file per kit (Zynthian loads presets
  one by one), banks in the manifest (`lv2:appliesTo`, as Zynthian finds
  them), bank labels the folder names (with the folder above where they
  repeat). The round trip test is bit exact.
- **Symbols** (0.1.0, `tests/symbols.txt` frozen again): renamed
  `<bd,t1,t2,sd>_mod_eg_decay/_mod_eg_slope/_mod_pitch_amount` ->
  `_modeg_decay/_modeg_slope/_modeg_pitch`, `sd_osc_noise_freq/_mix` ->
  `sd_noise_freq/_mix`, `sd_ampeg_repeat` -> `sd_noise_repeat`,
  `cy_ampeg_repeat` -> `cy_modosc_repeat` (16); kept all others, among them
  the velocity ports `<voice>_mod_vel_*` (now in the Velocity group) and
  the drums' `_fm_*` and cymbal / hi-hat `_modosc_*` (the new scheme's
  names); 84 new.
- **Engine copy unchanged** (`engine/Synth_LXR/ORIGIN.md`).
- **CPU** (desktop, x86_64, the render test's kit scenario, 5 runs each):
  v1 216.7 ns/sample at 44.1 kHz (block 256), 228.4 at 48 kHz (block 960);
  v2 219.0 and 229.0 (+1 % / +0.3 %, about the noise): the extra work is
  the engine mask check per control per `run()`.
- **Test host**: `common/testhost` got `th_control_symbol()`.
- Open: the armv7 package and the phone check (steps 5-6, coordinated with
  the device-testing session), the nura recipe's bump to 0.1.0 (the draft
  `packaging/APKBUILD` here says 0.1.0), listening to the factory presets.
  A v1 quirk kept: the FX bus' modulation targets are labelled with the
  bass drum ("BD FX Param 1"), as the engine's target table groups them.

## 15. v2.1 (0.2.0, 2026-11-26): the LXR CC switch

`master_lxr_cc` (Master group, a toggle, off by default): CCs and NRPNs on
any channel to `lxr_engine_midi_cc()` (CC n = parameter n-1, NRPN n =
128+n), except the engine selection NRPN 98 (the selector ports own the
engines); the ports keep their values. Off by default because a Zynthian
chain passes pedal (64, 66, 67, 69), keyboard (7, 10, 11) and panic
(120-123) CCs that would change drum parameters unseen. For the LXR
project converter's parameter locks (`CONVERTER_PLAN.md`, its §8 has the
implementation notes). Port 308 after the others, symbol frozen; tests in
the render test (bit exact against the engine driven directly).


## 16. 0.3.0 (2026-11-28): the LXR's sequencer

OpenElixir-02's step sequencer in the engine copy and the plugin (Host /
Internal clock, the project as LV2 state, the panel ports, the project to
preset tool): `SEQUENCER_PLAN.md` (§9 the ports, §10 the implementation
notes). The engine copy's `LV2:` changes: `engine/Synth_LXR/ORIGIN.md`.


## 17. 0.4.0 (2026-12-15): MDT sync, the engine at the host's rate

### 17.1 The sync

MDT's `Synth_LXR` changes since the copy (silence skipping, `LXR_SAMPLE_RATE`)
merged three-way, no conflicts (`engine/Synth_LXR/ORIGIN.md`). The skipping
is bit exact for the drum engine and every FX type (test `silence_skip`);
the noise voices' random numbers differ (one shared generator no longer
advanced by silent voices), so the plugin's output with snare, cymbal or
hi-hat engines differs from 0.3.2's from the first block (50 ms levels
within 0.55 dB, overall 0.03 dB). Built with `-DLXR_SKIP_SILENCE=0` it is
0.3.2's bit for bit (16 renders at 44.1 and 48 kHz, every FX type). The
plugin's tests compare it with the engine it is built with, so they did
not need changes.

### 17.2 Does the engine sound the same at 48 kHz?

Measured with `tests/rate_eval.c` (the engine alone, one voice or feature
at a time, values in physical units) at 44.1 kHz and at other rates, first
with only `REAL_FS` following the rate (as MDT's `LXR_SAMPLE_RATE` does),
then with the 0.4.0 changes. The differences from 44.1 kHz (relative,
or in dB for the dB rows):

| Measurement | 44.1 kHz | 48 kHz, `REAL_FS` only | 48 kHz, 0.4.0 | 96 kHz, `REAL_FS` only | 96 kHz, 0.4.0 |
|---|---|---|---|---|---|
| osc_hz_coarse31 | 48.99 | +0.0 % | +0.00 % | +0.0 % | -0.00 % |
| osc_hz_coarse60 | 261.56 | +0.0 % | +0.00 % | +0.0 % | +0.00 % |
| osc_hz_coarse100 | 2636.40 | -0.0 % | -0.00 % | -0.0 % | -0.00 % |
| ampeg_decay40_ms_20dB | 579.00 | -8.3 % | +0.00 % | -54.6 % | +0.78 % |
| ampeg_decay40_ms_40dB | 645.50 | -8.3 % | +0.00 % | -54.1 % | +0.62 % |
| ampeg_decay90_ms_20dB | 3121.50 | -8.1 % | +0.05 % | -54.2 % | +0.14 % |
| ampeg_attack70_ms | 124.00 | -8.9 % | +0.00 % | -58.1 % | +0.00 % |
| modeg_hz_2_12ms | 726.39 | -4.3 % | +0.02 % | -27.6 % | +0.14 % |
| modeg_hz_20_40ms | 315.01 | -2.8 % | +0.03 % | -17.0 % | +0.07 % |
| modeg_hz_60_100ms | 261.57 | -0.0 % | -0.00 % | -0.0 % | -0.00 % |
| modeg_hz_settled | 261.56 | -0.0 % | +0.00 % | -0.0 % | -0.00 % |
| fm_osc_hz | 1480.32 | +0.0 % | +0.00 % | -0.0 % | +0.00 % |
| transient2_p0.5_ms | 99.95 | -8.1 % | +0.00 % | -54.1 % | -0.01 % |
| transient2_p1.0_ms | 49.98 | -8.1 % | +0.00 % | -54.1 % | +0.00 % |
| transient2_p2.0_ms | 24.97 | -8.1 % | +0.14 % | -54.1 % | +0.09 % |
| transient5_p0.5_ms | 99.95 | -8.1 % | +0.00 % | -54.1 % | -0.01 % |
| transient5_p1.0_ms | 49.98 | -8.1 % | +0.00 % | -54.1 % | +0.00 % |
| transient5_p2.0_ms | 24.99 | -8.1 % | +0.05 % | -54.1 % | +0.00 % |
| transient13_p0.5_ms | 99.41 | -8.1 % | +0.01 % | -54.1 % | -0.00 % |
| transient13_p1.0_ms | 49.71 | -8.1 % | +0.01 % | -54.1 % | +0.01 % |
| transient13_p2.0_ms | 24.85 | -8.1 % | +0.01 % | -54.1 % | +0.01 % |
| snap_p0.5_integral_ms | 134.10 | -8.1 % | +0.00 % | -54.1 % | +0.00 % |
| snap_p0.5_length_ms | 14.51 | -8.1 % | +1.06 % | -54.1 % | +1.06 % |
| snap_p2.0_integral_ms | 48.76 | -8.1 % | +0.00 % | -54.1 % | +0.00 % |
| snap_p2.0_length_ms | 4.35 | -8.1 % | +22.50 % | -54.1 % | +7.19 % |
| lfo_sync0_hz | 6.57 | -0.0 % | -0.01 % | +0.0 % | +0.02 % |
| lfo_sync4_hz | 1.00 | -0.0 % | -0.02 % | -0.0 % | -0.02 % |
| filter_tone_hz | 2636.42 | -0.0 % | -0.00 % | -0.0 % | -0.00 % |
| filter_t0_c60_r0_dB | -16.21 | +1.25 | +0.03 | +9.60 | +0.17 |
| filter_t0_c80_r0_dB | -8.40 | +0.90 | +0.02 | +5.86 | +0.10 |
| filter_t0_c70_r100_dB | -9.05 | +1.58 | +0.03 | +11.47 | +0.18 |
| filter_t2_c60_r0_dB | -7.42 | +0.49 | +0.02 | +3.18 | +0.10 |
| filter_t1_c90_r0_dB | -2.96 | -0.50 | +0.00 | -6.77 | +0.02 |
| decimation_voice40_hz | 3308.57 | +8.9 % | +0.00 % | +117.8 % | +0.00 % |
| decimation_all80_hz | 10185.71 | +8.8 % | +0.00 % | +117.7 % | +0.03 % |
| delay_t50_echo_ms | 84.25 | -6.8 % | +0.00 % | -47.8 % | +0.00 % |
| delay_t90_echo_ms | 143.75 | -7.7 % | -0.17 % | -50.4 % | -0.17 % |
| delay_t120_echo_ms | 703.00 | -8.1 % | -0.04 % | -54.0 % | -0.04 % |
| limiter_before_dB | -0.00 | -0.00 | -0.00 | +0.00 | -0.00 |
| limiter_at_400ms_dB | -3.72 | +0.29 | -0.05 | +2.74 | -0.03 |
| limiter_recovery_1dB_ms | 213.00 | -8.5 % | +0.00 % | -53.1 % | +0.00 % |
| djfilter_30_dB | -18.12 | +0.03 | +0.03 | +0.16 | +0.16 |
| djfilter_100_dB | 0.38 | +0.00 | +0.00 | +0.01 | +0.01 |
| distortion_dB | 4.89 | +0.10 | -0.00 | +0.59 | +0.02 |
| snare_noise_zc_hz | 3245.95 | +0.7 % | -6.76 % | +3.4 % | -19.05 % |
| snare_noise_rms_dB | -11.40 | +0.01 | -0.07 | +0.08 | -0.23 |

What depends on the rate, and how 0.4.0 handles it:
- **Right already** (`REAL_FS`): the oscillators' and FM / mod oscillators'
  pitch, the LFOs (`LFO_SR`, free and synced), the DJ filter, the
  compressor, the ring modulator's carrier, the parameter one-poles built
  with `CALC_FILTER_FREQ`, the DC blockers, the idle second.
- **Per engine block** (the LXR's control rate: one step per 64 frames, so
  their speed scales with the rate): the amp EG (attack, decay, the repeat),
  the pitch / mod EG, the snap EG: steps scaled; the pitch EG's start
  moved by the block's lead (each block uses the value at its end), the
  snap (2-10 blocks long) averaged over the 44.1 kHz steps.
- **Per sample, tuned for 44.1 kHz**: the transient samples (44.1 kHz data:
  the playback step), the SVF's cutoff (a fraction of the rate), the
  decimation's rate, the limiter's release, the delay's tone filter, the
  distortion's tone control and the RAT's four one poles and slew limit
  (coefficients converted, `1 - (1 - a)^(44100 / rate)`).
- **Fixed sizes**: the FX delay line (32767 samples = its longest delay):
  sized by the rate (a mask variable, 256 KB at most).
- **Left as is**: the parameter smoothers' per-sample coefficients (a few
  ms), the dither's noise shaping, the band-limited table choice, aliasing
  (the snare's noise crosses zero 7 % less often at 48 kHz: its
  sample-and-hold images no longer fold back above 22 kHz; level -0.07 dB).

**Decision**: the engine runs at the host's rate from 44.1 to 96 kHz
(`lxr_engine_set_rate()` at instantiate; 44.1 kHz stays bit exact), no
resampler there; below 44.1 kHz (the filter would be limited by the Nyquist
frequency, transients would skip samples) and above 96 kHz (the FX buffer,
CPU) the engine runs at 44.1 kHz with the resampler as before.

### 17.3 The plugin

- `instantiate()`: `lxr_engine_set_rate()` with the host's rate if
  44.1..96 kHz (an integer), else 44.1 kHz and the resampler.
- The sequencer: its ticks per engine block from the engine's rate; the
  host position where the next block is heard is the frames left in the
  current block (no resampler delay). The 48 kHz onset test: 1.06 ms late
  on every quarter (its quarters are whole blocks apart, so they land at
  the same block phase; less than a 48 kHz block, 1.33 ms).
- Tests: `rates` (the table's measurements at 48, 88.2, 96 kHz within
  tolerances: 0.2-3 % or 0.5 dB at 48 kHz, three times that above),
  `render` (48 / 88.2 / 96 kHz: the plugin bit exact against the engine
  run at that rate; the kit scenario's 10 ms levels within 1.5 dB of 44.1
  kHz; the bass drum's pitch within 0.1 %).
- CPU (desktop, x86_64, `-O2`, ns per output sample, median of 5; idle =
  no notes, playing = all tracks in 16ths at 120 bpm):

  | | 0.3.2 | 0.4.0 |
  |---|---|---|
  | 44.1 kHz / 256, idle | 182 | 10 |
  | 44.1 kHz / 256, playing | 186 | 95 |
  | 48 kHz / 960, idle | 195 | 7 |
  | 48 kHz / 960, playing | 196 | 92 |
  | 96 kHz / 960, idle | 112 (resampled) | 7 |
  | 96 kHz / 960, playing | 116 (resampled) | 93 |

  At 48 kHz the engine renders 8.8 % more frames than at 44.1 kHz and the
  resampler (13 % of the time on the phone, §12) is gone. On the phone to
  be measured.

### 17.4 Downloaded packs (`tools/lxrpack2lv2.py`)

LXR packs as downloaded (zip or folder) to one presets bundle per pack, a
bank per project (README "Converting downloaded LXR packs"). Notes:
- The project and bundle code moved from `lxr2preset.py` into
  `tools/edsbundle.py` (`ProjectChunk`, `port_values`, `Bundle`); the
  output of `lxr2preset.py` is byte-identical (checked on the nine real
  projects, with snapshots).
- Zips are staged (only LXR-named regular files, size limits, unsafe
  members skipped and reported), so the converters read plain folders.
- A project "with patterns" is one with at least one step; the factory
  image's PROJ00 ("HrtlKits") and the DLC kit project have none and become
  kit presets. Since 2026-12-16 a project gives a self-contained preset per
  pattern with steps (the whole project as state, starting on that pattern;
  "NN NAME", unnamed patterns named after their kit), as the LXR and MDT
  list them; `--project` keeps one preset per project. (Before: one
  project preset plus optional port-only `--per-pattern` presets acting on
  the project loaded last, which showed a single entry per project.)
- Real packs (read only, output in scratch): DLC 33 presets / 2 banks
  (0.9 MB, zip = folder byte for byte), UNTZ 17 / 1 (0.6 MB), factory 113
  / 6 (3.5 MB); 48 + 1 placeholder kits left out; kit values out of range
  (a hi-hat transient wave of 24 in many factory kits, PROJ05's start kit:
  waves 20 / 17 / 7, FX type 5) keep the init kit's; sord_validate passes,
  lilv restores a factory project preset (236905 bytes of state).

### 17.5 Factory pattern presets (`tools/make_factory.py`)

Nine styles (README "Factory pattern presets"), each an LXR project made
in code (patterns with `lxrformat.pack_pattern()`, kits from the factory
kits' port values plus settings, mapped to kit parameters per slot engine
and back exactly) and a preset with the project as state (via
`edsbundle.py`, as `lxr2preset.py`). Decisions:
- One self-contained preset per style (its own project), not one project
  with all styles plus port-only presets: a port-only preset would depend
  on the project loaded before. Size: 8.0-8.3 KB of state per style (the
  project chunk keeps only present patterns and kits; 0.5.0: 420-560
  bytes, §19), 260 KB of TTL in all (0.5.0: 150 KB), most of it the port
  values (as every project preset has them, so
  Zynthian's controls show the kit).
- In the plugin's bundle: `patterns.ttl`; its manifest entries are
  generated by `make_factory.py` (`tools/factory_patterns.manifest.ttl`)
  and appended by `gen_ttl` (new optional argument), so `manifest.ttl`
  stays one generated file; `regenerate` runs gen_ttl, make_factory.py,
  gen_ttl; `factory_regenerate` diffs.
- Levels: a per-style factor on every voice's volume, from renders
  (peaks -1 to -5 dBFS, RMS -16 to -19 dBFS); not listened to by a human
  yet: the WAVs (`factory_test BUNDLE WAV_DIR`) are for that.


## 18. 0.4.1 (2026-12-16): zynthian's package catalog

Goal: a listing in [zynthian-packages](https://github.com/zynthian/zynthian-packages)
(webconf *Library → Packages*) for stock ZynthianOS (vangelis / tomita), Tk
UI only. Research and drafts: zynthian-stuff
`results/2026-12-16-edrumsynth-upstream-proposal.md`. The layout and tools
follow dmtry3's zynthian-eka (in the catalog: `PACKAGING.md`). User
decisions: the sequencer stays on (`seq_mode` default Host); no further CPU
tests (the armv7 figure stands); releases from mdt-lv2 with eDrumSynth's own
tags `edrumsynth-vX.Y.Z`, separate from `va/`.

Decisions:

- **One self-contained bundle** (the catalog has no dependencies between
  packages and its scripts may not run pip): `edrumsynth.lv2` holds the
  plugin, its TTL and presets, the widget module and its help page
  (`zyngui/`, declared in the generated `manifest.ttl` as `<URI#zyngui>`,
  a `zyngui:widget`: zynthian-ui's case A, Eka's URI scheme) and the
  widget's library. The declaration moved here from uniwidgets
  (`declarations/edrumsynth-zyngui.lv2`, which declares another UI URI:
  until uniwidgets drops it, a system with both has two widgets for the
  plugin).
- **uniwidgets vendored, pinned, committed**: `third_party/uniwidgets/`
  holds the Tk-path files (14 files, 4,905 lines, 198 KB; no Qt, shim,
  standalone, ports, checker) and LICENSE, unchanged, at the commit in
  `PIN`. Committed rather than fetched at build time: reproducible, offline
  builds (the CI, nura's abuild, `mktarball.sh`), and the diff of a pin bump
  is reviewable. A bump: the new commit in `PIN`,
  `tools/update_uniwidgets.sh <checkout>`, ctest, commit both;
  `uniwidgets_pin` (`-DEDS_UNIWIDGETS_DIR`) checks the copy against the pin.
- **A private module name**: zynthian runs every widget in one Python
  process, so a copy named `uniwidgets` would serve every widget (the first
  one imported wins). The build renames the copy's absolute imports
  (`tools/uw_private.cmake`) and installs it as `edrumsynth_uw/`; the
  module loads it with `importlib` by its path (the package registered
  under its name before it runs, so its renamed imports resolve; nothing
  added to `sys.path`). Rewriting at build time keeps the committed copy
  byte-identical to uniwidgets.
- **Order**: an installed `uniwidgets` whose API fits (uniwidgets' rule:
  same major, minor >= the declaration's 0.2) wins (our Qt UI, Nura's
  package, a later zynthian copy), then the private copy (reused while its
  `PIN` is the same; an update of the bundle while the UI runs loads the
  new one), else `ImportError`: zynthian logs it and shows the controller
  pages (also oram, which has no `zyngui:widget` loader).
- **Version 0.4.1**: the bundle's content (widget, library, help) and its
  metadata (`doap:description`, the manifest's UI) changed; DSP, ports and
  presets didn't. The first tag would be `edrumsynth-v0.4.1`.
- **Licence**: root `LICENSE` and `NOTICE` (Erica Synths' section 7 terms as
  they apply: names, marking of modified versions), SPDX lines, the TTL's
  `doap:description` (based on the LXR firmware, modified, not affiliated);
  "LXR" only as the origin, never in names. No third-party kits shipped.
- **CI** (`.github/workflows/build.yml`, as Eka's): Debian trixie containers
  on x86_64 and arm64 runners, arm64 with `-mcpu=cortex-a72`
  (`EDRUMSYNTH_AARCH64_CPU`: Pi 4 and 5; empty for every other build),
  `tools/package.sh` (build, ctest, install, archive) and
  `tools/check-bundles.py` (lilv); `latest` prerelease from main, a release
  per tag. The catalog's arch names are `x86_64` / `arm64`
  (`zynpackage_arch` maps `aarch64`).
- **The catalog entry** is generated (`tools/package_version.py`) into
  `package/Plugins/eDrumSynth/`; the PR is the user's
  (`tools/package_pr.py`).

Open (outside mdt-lv2): uniwidgets fixes the Tk value-label overlap (AMP EG /
FILTER: "127.0000.000"), then the pin bump and a new screenshot
(`docs/1-zynthian-tk.png`, then `tools/package_version.py`); uniwidgets
stops installing `edrumsynth-zyngui.lv2`; a fresh Tk check at 800x480 (the
SEQ page never shown in Tk); the tag, the release, the forum post and the
PR (the user's accounts).

## 19. 0.5.0 (2026-12-16): the project state compressed

Problem (measured): a converted LXR project preset was about 360 KB of
TTL: the chunk 256 KB (64 patterns × 3663 bytes, every non-cleared
pattern in full, mostly default steps; 64 kits × 266; 64 songs × 72),
base64 a third more. Since `lxrpack2lv2.py` writes a self-contained preset
per pattern, a pack was 6-16 MB; factory presets, presets saved in
zynthian and zynthian snapshots carry the same chunk.

Decisions (the user's: no backward compatibility):

- **State version 2**: the 48-byte header as version 1 (uncompressed:
  masks, start, flags, name readable without decoding), then the payload
  (version 1's patterns, kits, songs, globals, current kit) compressed.
  Version 1 is neither read nor written any more: such a state is refused
  ("an older or unknown project version"), the project kept.
- **Our own codec, no dependency** (the bundle stays self-contained for the
  catalog, Debian / Alpine / Arch builds): LZ77 over the whole payload
  with LEB128 varints, no entropy coding (`engine/Synth_LXR/src/lxr_lz.c`,
  230 lines with comments; `tools/edsbundle.py` `lz_encode()` /
  `lz_decode()`). The encoder is specified to the byte (4-byte hash
  chains, 64 candidates, longest then nearest, one lazy step), so the
  converters' chunks equal the plugin's saved ones (`project_preset`,
  `lilv_preset`, `lilv_pack` and `lz_python` compare them).
- Measured on the real projects (9: `tmp/lxr`, read only; sums of the
  compressed payloads): this codec 39.9 KB, zlib -9 42.6 KB, LZMA 27.8 KB;
  per project 0.9-12 KB (UNTZ: 5.0 KB from 256 KB). Variants and
  transforms (minimum match 3 / 4, chain depth, greedy, XOR / delta /
  transposed patterns and kits) and why none was taken:
  `SEQUENCER_PLAN.md` §10.4. The patterns compress to about 1 KB per
  project; the kits' parameters are most of what's left, which only
  entropy coding would shrink (about 20-25 %).
- **Not in `run()`**: `save()` encodes, `restore()` decodes (both
  allocate: tables, payload); `run()` swaps the prepared project in as
  before. The decoder is bounds-checked (every length and distance against
  input and output, nothing after the end); `tests/lz_test.c` fuzzes it
  (cuts, changed, inserted and removed bytes, random input, guard bytes).
- **Patterns without steps stay** in the converters' projects: the codec
  makes them nearly free (60-110 bytes per project of 48-64 such patterns)
  and leaving them out would lose their names, kits, lengths and shuffle.
- Results: the UNTZ project's preset 25 KB of TTL (the chunk 5.0 KB, base64
  6.7 KB; the rest are the control values); a factory style's state
  420-560 bytes (8 KB), `patterns.ttl` 150 KB (230 KB); the real packs
  (default / `--project`): DLC 0.71 / 0.31 MB (5.8 / 0.6), UNTZ 0.40 /
  0.026 MB (5.5 / 0.35), the factory SD image 2.1 / 1.2 MB (15.7 / 2.6;
  most of `--project` is its 62 kit presets). The control values (about
  18 KB of TTL per preset) are now most of a preset.
- Real projects restored through lilv and saved again: 67 of 85 presets
  identical; the 18 others start on a kit with a value the engine refuses
  (`hh_trans_wave` 24, reported by `-v`): the engine's current kit keeps
  the previous value there (as before, §10.4 of `SEQUENCER_PLAN.md`).
- Version 0.5.0 (`lv2:minorVersion 5`, `microVersion 0`): the state's
  format changed; DSP and ports didn't. The catalog entry
  (`tools/package_version.py`) and the tag are made at the release.

## 20. 0.5.1 (2026-12-18): the pages in the widget's order

Problem: zynthian's controller pages (the encoders, paging) came in the
LXR's sub page order and the widget in its own (MIX with engine, level,
pan, drive; MOD OSC / MOD WAVE; the SEQ page's sections), so paging
through one didn't match the other, and the widget's highlighted encoder
group wasn't a zynthian page.

Decisions:

- **Order = what the widget draws**, voice by voice (zynthian shows every
  voice's pages, the widget one voice at a time): BD SOUND (MIX, OSC, AMP
  EG, FILTER), BD MOD (TRANSIENT, MOD EG, FM, NOISE, MOD OSC, MOD WAVE,
  LFO), TOM 1 ..., HI-HAT; FX (FX, FX 2, MASTER); SEQ (the transport row,
  then the sub pages STEP, TRACK, PATTERN). The MOD tab shows only the
  engine's sections, zynthian every engine group: the tab is built with
  each engine and the orders merged (each kept, ties to the lower
  engine): the declaration's own order. Groups the widget doesn't show
  come after the shown ones of their voice (FX / master, sequencer); in a
  group the widget's controls first, its buttons (triggers) next, the
  rest last.
- **One source**: `tools/page_order.py` builds the declaration headless
  with the bundled uniwidgets runtime (no tkinter) and walks its node tree
  (encoder groups as the runtime forms them, bound controls outside
  sections, `zw.pulse` buttons; the header's controls, on every view, left
  out) -> `tools/page_order.txt` (committed, like the TTL) ->
  `tools/gen_ttl.c --order` sets the group and port priorities. Chosen
  over an order table in `gen_ttl.c` that the widget would mirror: the
  widget's layout (also `seq_view()`, which is code) is the reference,
  and a changed layout changes the pages at the next `regenerate`.
- **Every encoder group of the widget is one zynthian page** (`pages`
  test, for every view: voice, tab, engine, SEQ sub page). That needed
  groups to change where the widget's sections cut them differently:
  - the voices' sample rate and audio out leave Mix for a group of their
    own at the voice's end, *Voice* Rate / Out (Mix = the widget's MIX,
    one page; the extra page comes last, not between MIX and OSC). The
    ports stay where they are (moved to the group after collecting, so
    indices don't change); the modulation target labels keep "Mix"
    ("BD Mix Sample Rate"; the label takes the sub page's name);
  - the sequencer's inputs as the SEQ page: Seq Transport (the transport
    row: mode, play, edit page; with edit step), Seq Step, Seq Step Locks
    (lock 1, lock 2, then their values: the widget's column of steppers),
    Seq Track (edit track, length, Euclid steps, rotation), Seq Mutes, Seq
    Pattern (edit pattern, pattern), Seq Kit / Song, Seq Groove (shuffle,
    tempo), Seq Step Buttons (the grid's taps), Seq Actions (the buttons'
    triggers); Seq Select is gone. Which ports are saved
    (`pprops:notAutomatic`) is now a list in `panelNotSaved()`, the same
    ports as before;
  - Mod Osc stays one group of 7 (pages MOD OSC and MOD WAVE): with a
    paging of 8 controls at once it stays whole; LFO (8) the same.
- **Not padded**: Seq Pattern and Seq Groove are pages of two (the
  widget's PATTERN and GROOVE sections), Amp EG, Transient, Mod EG, Noise
  of three; voices are 14 pages each (even: pairs of pages stay aligned
  with a voice's start; the SOUND tab = the first two pairs).
- Unchanged: port indices, symbols, ranges, scale point labels, saved
  ports, defaults, `ports.h`, presets. 74 + 10 input groups, 105 pages
  (68 + 9, 104).
- Checked against zynthian-ui's own code: `zynthian_lv2._get_plugin_ports`
  (lilv), the priority line of `get_lv2_controllers_dict` and
  `zynthian_engine.generate_ctrl_screens`, imported with stubs for the
  rest, on the built bundle: the same 105 pages as the test's
  reimplementation.
- What zynthian's algorithm can't express: a page that is a part of a
  group other than in fours from its start (so a section of fewer than 4
  controls needs its own group: Seq Pattern, Seq Groove), a group's pages
  apart (the Velocity and Rate / Out pages can't sit inside a voice's
  other pages without groups of their own), and the widget's per-engine
  views (zynthian shows every engine's groups; the inactive ones stay).
