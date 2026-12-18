# eDrumSynth

Version 0.5.0 (the project state compressed: a converted LXR project is
5-12 KB instead of 240-256 KB; 0.4.1: the zynthian widget in the bundle,
for zynthian's package catalog; 0.4.0: the engine at the host's rate,
synced with MDT; 0.3: the
LXR's own step sequencer in the plugin; v2.1: the "LXR CC" switch; v2:
engines per voice slot, MIDI modes, kit presets and the kit converter;
changes: [Changes in 0.5.0](#changes-in-050), [Changes in 0.4.1](#changes-in-041), [Changes in 0.4.0](#changes-in-040), [Changes in 0.3.2](#changes-in-032), [Changes in 0.3.1](#changes-in-031), [Changes in
0.3.0](#changes-in-030), [Changes in
0.2.0](#changes-in-020), [Changes in 0.1.0](#changes-in-010)). The
sequencer, its panel ports and its state: [The sequencer](#the-sequencer);
LXR projects as presets the plugin plays: [LXR projects as
presets](#lxr-projects-as-presets); as Zynthian snapshots (zynseq):
[LXR projects as Zynthian snapshots](#lxr-projects-as-zynthian-snapshots).

Synthesized drums as an LV2 instrument: MicroDexed-touch's drum engine (the
voices of the OpenElixir-02 firmware for the LXR-02 drum machine, based on
the open source LXR V2 firmware by Erica Synths), made for Zynthian on small
ARM devices (target: postmarketOS / nura armv7, Cortex-A7). Plain LV2 in C,
no GUI: Zynthian shows the controls in pages, with its envelope and filter
widgets on the amp EG and filter pages; desktop hosts show their generic UIs.

- URI `https://github.com/hjanetzek/mdt-lv2/edrumsynth`, bundle
  `edrumsynth.lv2`, binary `edrumsynth.so`, `doap:name` "eDrumSynth" (the
  Zynthian engine key `JV/eDrumSynth`). GPL-3.0-only with Erica Synths'
  additional terms ([Licence](#licence)). "LXR" is an Erica Synths
  trademark; this is not affiliated with Erica Synths.
- 6 voices on 7 tracks: bass drum, tom 1, tom 2, snare, cymbal, hi-hat closed
  and open; each voice slot runs any of the four engines (drum, snare,
  cymbal, hi-hat; default: the stock ones). The LXR's init kit, the FX bus
  (distortion, ring modulator, compressor, delay), the DJ filter and the
  limiter. Factory presets, and a converter for LXR / MDT `.snd` kits.
- The LXR's step sequencer (OpenElixir-02's): patterns with parameter
  locks, flams, shift, probabilities, track lengths, shuffle, a kit per
  pattern, songs; it follows the host's transport (Zynthian's), edited
  through the Seq controls; the project is the plugin's LV2 state.
- One MIDI input (atom, with the host's transport), one stereo output. One
  instance per process (the engine is global state; jalv / Zynthian run one
  plugin per process): a second instance in the same process is refused.
- The plan and its decisions: [PLAN.md](PLAN.md).

## The zynthian widget

The bundle declares a zynthian widget (`manifest.ttl`: `<URI> ui:ui
<URI#zyngui>`, a `zyngui:widget` with `ui:binary
<zynthian_widget_edrumsynth.py>` and `zyngui:help
<zynthian_widget_edrumsynth.html>`), which zynthian's Tk UI (vangelis /
tomita, zynthian-ui since a1527c99) loads from the bundle; older zynthians
show the controller pages. Sources: `zyngui/` (the module is a uniwidgets
declaration: voices with audition pads, SOUND / MOD / FX pages, the
sequencer's SEQ page; the help page). Desktop hosts ignore it.

The module needs the uniwidgets library, which a stock zynthian doesn't
have, and a catalog package may not install anything outside its bundle.
So the bundle carries a copy of uniwidgets' Tk runtime:

- `third_party/uniwidgets/`: the library's Tk-path files (`__init__.py`,
  `core/{__init__,binding,bundle,draw,gestures,layout,marks,models,nodes,runtime,theme,widget}.py`,
  `tk/__init__.py`, about 200 KB of pure Python) and its `LICENSE`
  (GPL-3.0-or-later), unchanged, at the commit in `third_party/uniwidgets/PIN`
  (the one line to change; `tools/update_uniwidgets.sh [SOURCE]` then
  refreshes the copy from a uniwidgets checkout or GitHub, `--check`
  compares). Committed, so builds are reproducible and offline (the
  release CI, nura's abuild).
- The build puts it into the bundle as the package **`edrumsynth_uw`**
  (`tools/uw_private.cmake`: the absolute `from uniwidgets...` imports
  renamed, nothing else; with `LICENSE`, `PIN`, `README`). Never as
  `uniwidgets`: zynthian runs every widget in one Python process, and the
  first module named `uniwidgets` would serve every widget.
- The module's library (`_uniwidgets()` at its top): an installed
  `uniwidgets` whose API fits the declaration (`zw.API`: the same major,
  minor at least the declaration's `API = (0, 2)`, uniwidgets' own rule),
  else the bundle's `edrumsynth_uw` (loaded by path with `importlib`, not
  through `sys.path`; reused while its `PIN` is the same, reloaded when an
  update brought another). If neither loads, the import raises
  `ImportError`: zynthian logs it and shows the controller pages.

## MIDI: the General MIDI drum map, Kit and Multi mode

The Master group's **MIDI Mode** (`master_midi_mode`):

- **Kit** (default): note-ons on any channel trigger the tracks at their
  tuned pitch with the note's velocity (the table). Right for a Zynthian
  chain on one MIDI channel.
- **Multi**: channel 10 plays the drum map; channels 1-7 play tracks 1-7
  chromatically (note 60 = the tuned pitch, 72 an octave up; channel 7 is the
  open hi-hat), with the note's velocity; other channels are ignored. For a
  chain set to all MIDI channels ("ALL MIDI CHANNELS" in the chain options).

Note-offs and other notes are ignored; CCs too unless the LXR CC switch is
on (below; Zynthian MIDI-learns the controls instead); `src/notemap.h`.

| Notes | Track |
|---|---|
| 35, 36 | bass drum |
| 45, 47, 48, 50 | tom 1 |
| 41, 43 | tom 2 |
| 37, 38, 39, 40 | snare |
| 49, 51, 52, 55, 57, 59 | cymbal |
| 42, 44 | hi-hat closed |
| 46 | hi-hat open (closed and open choke each other) |

Events take effect at the next 64-frame engine block (1.45 ms at 44.1 kHz,
as the LXR; 1.33 ms at 48 kHz); the timing doesn't depend on the host's block size. A
`time:Position` with `time:beatsPerMinute` sets the tempo the LFOs' clock
sync follows (else 120).

## LXR CC: the LXR's CC / NRPN map

The Master group's **LXR CC** (`master_lxr_cc`, a toggle, **off** by
default). On, CCs and NRPNs on any channel set the engine's parameters as
the LXR's MIDI implementation (`lxr_engine_midi_cc()`): CC n sets parameter
n-1, NRPN n (CC 99 coarse, CC 98 fine, then data entry CC 6) parameter
128 + n; CC 0 (bank select) and CC 1 (mod wheel) set nothing; the engine
selection NRPN 98 (OpenElixir-02: value = slot * 4 + engine) is dropped,
the engine selector ports own the engines. Off, CCs are ignored as before.

A CC changes the engine, not the control: the ports keep their values, and
the next change of a control (or of its voice's engine) wins. This is what
the LXR's parameter locks need: the LXR project converter plays them as
CC / NRPN events from zynseq, with the restores to the kit values as events
too, and its snapshots turn the switch on.

Why off by default: a Zynthian synth chain passes the sustain / sostenuto /
soft / hold pedals (CC 64, 66, 67, 69) and, depending on its `cc_route`,
keyboard CCs such as volume (7), pan (10), expression (11) and the panic
messages (120-123, sent when chains are removed or stopped). With the
switch on, each of them would set a drum parameter (CC 64 = parameter 63,
CC 121 = 120, ...), changing the sound without any control showing it.
Turn it on only where the CCs reaching the chain are meant for the engine
(the converter's snapshots: the chain's `cc_route` lists exactly the
locked CCs and 6, 98, 99).

## Ports and Zynthian pages

Port 0 is the MIDI input, 1 and 2 the outputs (`pg:mainOutput`), 3..308 the
306 controls: an engine selector per voice, every voice parameter of the
engine's menu pages for every engine, the FX bus and the master
parameters. One `pg:group` per voice sub page (and per engine family);
Zynthian orders groups and controls by `lv2:displayPriority` and shows 4
controls per page ("Bass Drum LFO 1", "Bass Drum LFO 2"). The pages come
in the order of [the zynthian widget](#the-zynthian-widget), a page per
encoder group of the widget (its four knobs), in the order the group's
controls are drawn ([below](#page-order-the-widgets-order)):

| Group (per voice), in page order | Controls | Pages |
|---|---|---|
| *Voice* Mix: **engine**, volume, pan, drive | 4 | 1 |
| *Voice* Osc: coarse, fine, waveform, pulse width | 4 | 1 |
| *Voice* Amp EG: attack, decay, slope (hi-hat: attack, decay closed, decay open, slope) | 3 (4) | 1 |
| *Voice* Filter: cutoff, resonance, type, drive | 4 | 1 |
| *Voice* Transient: waveform, volume, frequency | 3 | 1 |
| *Voice* Mod EG (Drum/Snare): mod EG decay, slope, pitch mod | 3 | 1 |
| *Voice* FM (Drum): amount, freq, wave, mode | 4 | 1 |
| *Voice* Noise (Snare): noise freq, noise mix, repeat | 3 | 1 |
| *Voice* Mod Osc (Cym/HH): freq 1, gain 1, freq 2, gain 2; wave 1, wave 2, repeat (cymbal only) | 7 | 2 |
| *Voice* LFO: frequency, amount, waveform, clock sync; retrigger, offset, destination voice and parameter | 8 | 2 |
| *Voice* Velocity: destination, amount, volume mod | 3 | 1 |
| *Voice* Rate / Out: sample rate, audio out (the Mix sub page's, since 0.5.1 a group of their own) | 2 | 1 |
| FX Bus: type, dry/wet, FX param 1-4, distortion type, delay mode; audio out, compressor ratio, ring mod waveform | 11 | 3 |
| Master: DJ filter, DJ resonance, sample rate (all voices), limiter; MIDI mode, LXR CC | 6 | 2 |

The voices in track order (bass drum, tom 1, tom 2, snare, cymbal, hi-hat),
each 14 pages, then FX Bus and Master: 74 groups, 89 pages. Then the
sequencer's panel (0.3.0, ports 309..424 (418-424 since 0.3.2)): 10 input
groups (54 controls, 16 pages) and 4 output groups (55 monitors):

| Group (sequencer), in page order | Controls | Pages |
|---|---|---|
| Seq Transport: mode, play, edit page, edit step | 4 | 1 |
| Seq Step: velocity, note, probability, flam; shift | 5 | 2 |
| Seq Step Locks: lock 1, lock 2, lock 1 value, lock 2 value | 4 | 1 |
| Seq Track: edit track, length, Euclid steps, Euclid rotation | 4 | 1 |
| Seq Mutes: bd, t1, t2, sd; cy, hhc, hho | 7 | 2 |
| Seq Pattern: edit pattern, pattern (to play) | 2 | 1 |
| Seq Kit / Song: kit, song, kit autoload, song mode | 4 | 1 |
| Seq Groove: shuffle, tempo | 2 | 1 |
| Seq Step Buttons: step 1-16 | 16 | 4 |
| Seq Actions: clear track, Euclid, copy pattern, paste pattern; clear pattern, store kit | 6 | 2 |

105 pages in all. The list: `build/gen_ttl --order tools/page_order.txt
--pages`, every page with its controls: `ctest --test-dir build -R pages
-V`; the panel's ports: [SEQUENCER_PLAN.md §9](SEQUENCER_PLAN.md).

### Page order: the widget's order

Zynthian (zynthian-ui: `zyngine/zynthian_engine_jalv.py`
`get_lv2_controllers_dict`, `zyngine/zynthian_engine.py`
`generate_ctrl_screens`) gives each control the priority port + 1000000 ×
group (`lv2:displayPriority` of the port and of its `pg:group`, the group's
when above 0), sorts all controls by it, highest first, takes the groups
in the order their first control comes and cuts each group into pages of
4 ("Name" with up to 4 controls, else "Name 1", "Name 2", ...). So the
groups' priorities give the pages' order, the ports' the order in a page.

The priorities are generated from the widget, so the two can't drift:

- `tools/page_order.py` builds the widget's declaration headless
  (uniwidgets' runtime from `third_party/uniwidgets`, no tkinter) on the
  port map's controls and walks what it draws: voice by voice (BD, TOM 1,
  TOM 2, SNARE, CYMBAL, HI-HAT) the SOUND tab (MIX, OSC, AMP EG, FILTER),
  then the MOD tab (TRANSIENT, MOD EG, FM, NOISE, MOD OSC, MOD WAVE, LFO:
  the sections follow the voice's engine, so the tab is built with each
  engine and merged), then FX (FX, FX 2, MASTER), then SEQ (the transport
  row; STEP, TRACK, PATTERN); in a view top-left to bottom-right: the
  encoder groups, the controls outside sections, the buttons' triggers
  (the header's MIDI mode and LXR CC are on every view and left out). It
  writes `tools/page_order.txt` (committed).
- `tools/gen_ttl.c --order tools/page_order.txt`: a group comes where its
  first control is in that order; groups the widget doesn't show
  (Velocity, Rate / Out, the step buttons, the actions) after the shown
  ones of their voice (of FX / master, of the sequencer); in a group the
  widget's controls in its order, then its buttons, then the rest (LFO 2,
  FX Bus 3, Master 2). Group priorities count down from the first page's
  group, port priorities from 100 in each group; the port map
  (`tools/edrumsynth_ports.json`) has them too (`priority`, `groups`).
- The `regenerate` target runs both. The `pages` test checks that
  `tools/page_order.txt` is the widget's order, computes zynthian's pages
  from the port map (and from the bundle through lilv as zynthian reads it,
  where lilv's Python bindings are installed), and checks that the
  widget's controls come in the pages in its order and that every encoder
  group of every view (each voice, tab and engine, the SEQ sub pages) is
  one page: the page's controls that view shows are the group's, in its
  order (a page may also hold a control the view hides for its engine:
  the cymbal's repeat on the Mod Osc 2 page with the hi-hat engine).
- So a change of the widget's layout changes the pages (after
  `regenerate`); a group the widget splits differently from the pages
  (more than 4 controls, or two sections in one port group) fails the
  test.

Port indices and symbols don't change with the order (only priorities and
groups: page names and order; MIDI learn, presets and snapshots go by
symbol).

### Engines per voice

Each voice's **Engine** (`<voice>_mix_engine`: Drum, Snare, Cymbal,
Hi-Hat) selects the slot's voice engine, as OpenElixir-02's engine menu.
The parameters every engine has (oscillator, amp EG, filter, transient,
velocity, LFO, mix) are one set of controls per voice. The engine specific
ones (the LXR's 7 "roles" per slot: one parameter number each, whose meaning
depends on the engine) are in the engine groups, each control marked with
the engines it applies to (its `rdfs:comment`): Mod EG for the drum and
snare engines, FM for the drum, Noise for the snare, Mod Osc for the cymbal
and hi-hat engines. The plugin sends a slot only the controls of the
engine it runs; the other engine groups' controls keep their values and
have no effect until the engine is switched. Switching an engine resets
the slot in the engine (its parameters to the engine's defaults, the
modulation targets on its engine specific parameters off), then the
plugin sends the voice's controls again where they differ: the controls
win. Presets bring sensible values with them; the engine groups' defaults
are the engine's own (the values a switch to that engine gives).

The engine specific parameters per slot (`build/gen_ttl --engines`; slot 1:
82 FM amount / noise mix / mod osc gain 1, 83 FM freq / noise freq / mod
osc freq 1, 74 pitch mod / mod osc freq 2, 78 mod EG slope / mod osc gain
2, 70 mod EG decay / mod osc wave 2, 20 FM wave / mod osc wave 1, 134 FM
mode / repeat (snare, cymbal); the other slots have their own numbers,
the same way).

The open hi-hat (track 7, note 46, Multi channel 7) is the second trigger
of the hi-hat slot (6) whatever its engine: with another engine it
retriggers the slot's voice with its own amp decay (`hh_ampeg_decay_open`),
so the two tracks still choke each other.

### Symbols, types, widgets

- Symbols are `<voice>_<group>_<name>` (`bd_osc_coarse`,
  `hh_ampeg_decay_open`, `bd_fm_amount`, `sd_noise_freq`, `fx_p1`,
  `master_limiter`; the velocity controls kept 0.0.1's `<voice>_mod_vel_*`).
  **They are API** (Zynthian presets, snapshots, MIDI learn):
  `tests/symbols.txt` freezes them (0.1.0, plus 0.2.0's `master_lxr_cc`);
  never rename or remove one.
- Types: numbers are integer ports in the engine's range; signed values
  (tuning, pan, DJ filter) centred on 0 (coarse -60..67, pan -63..64);
  on/off as `lv2:toggled`; menus (engines, waveforms, filter types, ...)
  and the modulation destinations (229 targets: "BD Osc Coarse", ...) as
  enumerations. A destination on an engine specific parameter is labelled
  with what it is in each engine group: "BD FM Amount / Noise Mix / Mod
  Gain 1".
- Widgets: `param:attack` / `param:decay` on each amp EG's attack and decay
  (hi-hat: decay closed), `param:cutoffFrequency` / `param:resonance` on each
  filter: plain float ports 0..127 (Zynthian's widgets need that). The filter
  widget always draws a low pass, also for the other filter types.
- FX param 1-4 mean something else per FX type (distortion: drive, color,
  tone, volume; ring mod: frequency; compressor: attack, decay, threshold,
  gain; delay: time, range, tone, feedback): their `rdfs:comment` says it.
- `lv2:displayPriority` is in the lv2core namespace because Zynthian reads it
  there (the spec's is `port-props:displayPriority`);
  `../common/zynthian-schema.ttl` declares it for the validators.
- Not exposed: kit morph, the LO / HI outputs, parameters without a name in
  the menus (unused).
- `tools/edrumsynth_ports.json` (generated with the TTL) is the port map for
  tools: per control its symbol, index, engine parameter, slot, engines,
  range and value conversion (port value = engine value - offset), the
  engine selectors, the MIDI mode port and the LXR CC port; each port's
  `priority` and the groups (`groups`: in page order, with their
  priorities).

## Presets and kits

Factory presets (bank "Factory", `edrumsynth.lv2/presets.ttl`, made here):

- **Init**: the init kit, the stock engines.
- **Two Snares**: tom 2 runs the snare engine as a clap (mostly noise
  through a band pass, EG repeats).
- **All Drums**: every slot runs the drum engine: the snare slot a high tom
  with a rim click, the cymbal an FM bell, the hi-hat short and long FM
  noise clicks.

A kit preset sets every control that is in a kit: the engine selectors,
all voice controls (the inactive engine groups' at their defaults), the FX
bus and the overall sample rate; not the DJ filter, the limiter or the MIDI
mode.

### Where your presets and converted packs go

eDrumSynth reads no files of its own: presets, banks and converted packs
are LV2 presets that the host finds on its `LV2_PATH`.

- Zynthian's user preset folder `<my-data>/presets/lv2` (ZynthianOS:
  `/zynthian/zynthian-my-data/presets/lv2`) is on that path. Presets you
  save in Zynthian land there in the bundle `eDrumSynth.presets.lv2/`
  (a bank per Zynthian bank), with the sequencer's project in the
  preset's state.
- Converted packs: run `tools/lxrpack2lv2.py` on the pack (see
  [Converting downloaded LXR packs](#converting-downloaded-lxr-packs)),
  copy the resulting `eDrumSynth-<pack>.presets.lv2/` into that folder
  (or use `--install`), then refresh the presets (webconf) or restart
  Zynthian. Keep the converter's bundle names: `eDrumSynth.presets.lv2`
  is the bundle Zynthian writes your own presets into.
- Both survive updates and uninstalling the package: the package owns
  only the plugin bundle `edrumsynth.lv2`.

### Factory pattern presets

Bank "Factory Patterns" (`edrumsynth.lv2/patterns.ttl`, made here by
`tools/make_factory.py`, GPL-3.0-only as the plugin): a preset per style,
whose state is a small LXR project (its patterns, its kits, a song) that
the plugin's sequencer plays, starting on the style's first pattern; its
controls are that pattern's kit and the sequencer's settings (Host mode:
the host's transport plays it; the style's tempo for the Internal mode).
Every style has a second pattern (B: a fill or variation; switch with
`seq_pattern` 1, or song mode: song 0 plays A A A B or A A B B, looped).

| Style | Tempo | What it shows |
|---|---|---|
| House | 124 | four on the floor, off-beat open hi-hat, a 909-like clap (tom 2 as the snare engine: pure noise, three EG repeats, a short tail) on 2 and 4; B: tom fill (step notes), crash |
| Techno | 132 | "untz": a dry, punchy four-on-the-floor kick, the open hi-hat on every off-beat, quiet 16th ghost hats with probabilities, a light clap, tom accents with parameter locks (tom pitch); no cymbal; B: the open hats' filter opened step by step by locks |
| Breakbeat | 172 | two bars of syncopated kick and snare, ghost notes by velocity (velocity to volume); B: tom fill |
| Electro | 128 | an 808-like kick, FM toms played by step notes, a clap, the cymbal slot as an FM bell; B: its own kit (a kit per pattern) |
| Hip-Hop | 90 | boom bap with swing (the pattern's shuffle) and a laid-back snare (shift +2/8 step), a slightly decimated kit |
| Dub One Drop | 75 | kick and rim on 3 only, off-beat hats, a shaker; the rim and a tom into a dotted eighth delay with feedback |
| Polyrhythm | 120 | track lengths 16 / 5 / 7 / 12 / 9 / 3 against each other; B: 6 / 10 / 15 / 7 / 5 |
| Euclid | 110 | every track an Euclidean rhythm of its own length; B: other spreads |

Loading one replaces the plugin's project (as any project preset; edits
on the panel are kept only by saving a preset). Levels are evened out
(peaks -1 to -5 dBFS, RMS -16 to -19 dBFS at the styles' tempos).
`tools/make_factory.py --project-dir DIR` also writes the styles as LXR
project folders (for the LXR or MDT), `--snapshot DIR [--prog NNN]` a
Zynthian demo snapshot per style (one eDrumSynth chain on MIDI channel 10
loading the style, its tempo). The presets are generated and committed
(`cmake --build build --target regenerate` runs `make_factory.py` and
`gen_ttl`, which adds their manifest entries,
`tools/factory_patterns.manifest.ttl`); about 150 KB of TTL (a style's
state is 420-560 bytes, 8 KB before 0.5.0).

### Converting LXR / MDT kits

`tools/snd2lv2.py` (Python 3, no dependencies) turns `.snd` kits into an
LV2 presets bundle: a kit file, a folder of kits, or a tree such as MDT's
`/SYNTHKITS` (its own kits and one bank per folder below it); LXR project
folders work the same way. Each folder with kits becomes a bank, each kit a
preset "NN NAME". OpenElixir-02's engine block sets the engines (kits
without one: the stock engines); older LXR kits with fewer parameters load
with the missing ones 0, as in the engine. Placeholder kits ("Initkit",
EMPTY) are left out (`--all` keeps them).

```
tools/snd2lv2.py -o edrumsynth-kits.presets.lv2 /path/to/SYNTHKITS
cp -r edrumsynth-kits.presets.lv2 ~/.lv2/
# Zynthian: /zynthian/zynthian-my-data/presets/lv2/ (then refresh the presets)
```

No kits are shipped (the LXR's and MDT's kit collections have their own
licences). Kit parameters out of an engine's range (e.g. transient samples
the LXR had loaded) take the init kit's value, as the engine does.

## LXR projects as Zynthian snapshots

`tools/lxr2zynthian.py` (Python 3, no dependencies; with
`tools/lxrformat.py`, the LXR format, and `snd2lv2.py`'s kit mapping)
turns LXR-02 / OpenElixir-02 project folders (`NN-*.PAT`, `NN-*.SND`,
`NN-*.SNG`, `GLO.CFG`, `PRJ.NFO`) into Zynthian snapshots: load one and
play the project's patterns from the launcher, its kits switched by ZS3s.

```
tools/lxr2zynthian.py PROJDIR [PROJDIR...] [--patterns N...] [--songs N...]
                      [--mode hybrid|multi-all|kit] [--track-chains needed|all|none]
                      [--name NAME] [--prog NNN] [--one]
                      [--out DIR] [--presets] [--pc-events songs|all]
                      [--install HOST [--bank BANK]] [-v]

tools/lxr2zynthian.py /path/to/PROJ01 --prog 100 --out out --presets
# out/100-Easy Yo.zss, out/eDrumSynth-Easy-Yo.presets.lv2
scp "out/100-Easy Yo.zss" root@zynthian:/zynthian/zynthian-my-data/snapshots/000/
scp -r out/eDrumSynth-Easy-Yo.presets.lv2 root@zynthian:/zynthian/zynthian-my-data/presets/lv2/
```
(`--install HOST` does the same copies with ssh / scp as root.)

What a snapshot (schema 6, `NNN-Name.zss`, NNN = `--prog`) holds:

- chain 1: eDrumSynth with its mixer strip, MIDI Mode Multi; chain 0 the
  main mixbus. Layouts (`--mode`):
  - **hybrid** (default): chain 1 on MIDI channel 10. Its launcher column
    (10, "Kit") holds every track that plays at one pitch over the pattern,
    as General MIDI drum notes. A constant step note other than 60 (the
    factory projects store 63 on most steps) is folded into that pattern's
    ZS3: the voice's coarse tune and the oscillators a note moves (the drum
    engine's FM Freq, the cymbal's and hi-hat's Mod Osc Freq 1 / 2) k
    semitones up, which sounds exactly like note 60 + k (bit exact in the
    render test, also where the values reach the end of their range). A kit
    shared by patterns with different constant notes gets each pattern's
    fold in that pattern's ZS3.
    **Track chains** (`--track-chains`, default `needed`): a MIDI chain
    "LXR Tn" (no processors, MIDI thru to chain 1, on MIDI channel n) for
    each track whose step notes vary, or whose length doesn't divide its
    pattern's (a polyrhythm), in any converted pattern, and for track 7 when
    its constant note differs from track 6's (both play the hi-hat slot).
    Its column n holds all of that track's patterns with the step notes and
    the track's own length (repeated to whole beats: 7 steps -> a 28-step
    pattern), so it runs against the others as on the LXR; the kit column
    leaves the track out. Zynthian forwards an empty MIDI chain's input to
    eDrumSynth's MIDI input (Multi: channel n = track n at the note's
    pitch); chain 1 only listens to channel 10, so nothing plays twice.
    `all`: seven track chains, every track in its own column; `none`: no
    track chains (varying step notes play at the kit's pitch and
    polyrhythmic tracks restart with the pattern, both counted).
    Zynthian's pad view draws a column per chain (the chain's MIDI channel's
    sequences).
  - **kit**: hybrid with `--track-chains none` (simplest to edit in
    Zynthian; before 0.2.0's hybrid layout: MIDI Mode Kit without the
    tuning folds).
  - **multi-all**: the previous default: chain 1 on all MIDI channels,
    every track in its column n with the step notes, lengths in multiples
    of 4 steps native, others unrolled. It plays right, but the pad view
    shows no column for a chain on all channels.
- zynseq: one launcher row per pattern ("NN NAME"), then the songs as
  rows chained by follow actions (the next row; at the end back to the
  song's first row if it loops, else stop), sharing the patterns' zynseq
  patterns. Tempo from `GLO.CFG`.
- one ZS3 per pattern in pattern order (program change N = the N-th
  pattern, `"*/N"`): the pattern's kit (with its tuning folds) as all
  eDrumSynth controls (no preset, no plugin reload) and its launcher row
  selected; these list only chain 1, so the track chains' routing stays.
  Step through them with `zs3_next` / `zs3_prev` or program changes to
  browse the patterns with their kits, then launch the row. zs3-0 = the
  first pattern, with every chain (the track chains' `midi_out` = chain 1:
  Zynthian keeps a chain's MIDI outputs in the ZS3s only).
- eDrumSynth's [LXR CC](#lxr-cc-the-lxrs-cc--nrpn-map) switch on, the
  chains' `cc_route` = the CCs the locks use and 6, 98, 99 (a track's locks
  play in its column, through its track chain).

Steps: velocity, step notes (Multi), probability (zynseq's event chance),
flams (stutter: 2..8 hits in the step), shift (the event offset in eighths
of a step), shuffle (the pattern's swing: every second 16th later by up
to 2/3 of a step, as the LXR's shuffle delay; zynseq's swing 1.0 is half a
step, so shuffle above 95 is limited), parameter locks (CC / NRPN events,
restored to the kit value when the track's next step plays, as the LXR;
one the next played step of which is after the loop is restored at the
pattern's last step, so it is restored when the launcher changes the
pattern too; a lock of a folded tuning is folded too). Track lengths: see
the layouts above.

`--pc-events songs` adds a program change event (column 16, MIDI channel
16) at the last step of a song row whose next row has another kit, so the
kit follows the song (the ZS3 lands tens of milliseconds after the event:
the UI applies it); `all` also at step 0 of each pattern's row (it reloads
the ZS3 at every loop). `--one` puts several projects into one snapshot
(rows and ZS3s named with the project, each row with its project's tempo).
`-v` lists every step feature that isn't converted; the counts are always
printed. What isn't converted and why, and the factory projects' counts:
`CONVERTER_PLAN.md` §8.

## The sequencer

The LXR-02's sequencer (OpenElixir-02's `sequencer.c`, copied into
`engine/Synth_LXR/lxr/`, built by `engine/Synth_LXR/src/lxr_sequencer.c`)
plays a project of 64 patterns (7 tracks x 64 steps: velocity, note,
probability, two parameter locks, flam, shift; track lengths, shuffle, a
kit), 64 kits and 64 songs, as the LXR does: locks return to the kit's
value at the track's next step, a pattern switch happens at the end of the
playing pattern, a pattern loads its kit when it starts (kit autoload),
songs end or loop. Plan and notes: [SEQUENCER_PLAN.md](SEQUENCER_PLAN.md)
(§9: the ports, §10: how it works).

- **Clock** (`seq_mode`): Host (default): the host's transport
  (`time:Position`: Zynthian's / JACK's start, stop, locate, tempo); a
  start inside the song begins where the song would be. Internal:
  `seq_play` and `seq_tempo`. Off: MIDI only (0.2.0).
- **Timing**: the LXR's 96 PPQ clock, a tick per engine block at most:
  steps play at the first engine block at or after their time (0-1.45 ms
  late at 44.1 kHz, 0-1.33 ms at 48 kHz), measured where the block is heard
  (at rates through the resampler its delay compensated); bit exact
  against the engine's sequencer at 44.1 kHz.
- **Panel** (the Seq groups, 16 Zynthian pages; outputs for a widget): the
  pattern to play, song mode and song, kit autoload; the edited pattern,
  track, page and step; 16 step buttons; the step's velocity, note,
  probability, flam, shift and two locks; the track's length and the
  Euclid generator; mutes; the pattern's kit, store kit, clear, copy /
  paste. Outputs: running, playing / next pattern, song position, tempo,
  trigger flashes, mutes, each track's step, the page's steps of every
  track and the velocities, the selected step's fields. Edits apply when
  a control's value changes; triggers on a rise (send 0, then 1).
- **Kits and the controls**: a kit the sequencer loads (or a restored
  state's) is the sound until a control changes; a changed control sets
  its parameter; the engine selectors work as in 0.2.0.
- **State**: `save preset` stores the project (one chunk: a header and
  the LXR's pattern, kit and song files, compressed since 0.5.0: [the
  project state](#the-project-state)); a preset with a project replaces it
  at the next block, also while playing. 0.2.0 presets keep the project;
  presets and snapshots saved by 0.3.0-0.4.1 (state version 1) don't load
  their project any more (convert the LXR project again). Zynthian stores
  the state in snapshots with zynthian-ui's plugin state support (branch
  `plugin-state`, `docs/snapshot-plugin-state.md`: embedded as
  `lv2_state`, loaded after the preset); without it, snapshots keep only a
  preset reference.
- CPU: as 0.2.0 within the noise; playing, +0.1-0.5 % (desktop).

### The project state

One LV2 State property, `<https://github.com/hjanetzek/mdt-lv2/edrumsynth#project>`,
an `atom:Chunk` (POD, portable; base64 in a preset's TTL), version 2
(0.5.0; little endian, `lxr_sequencer.c`):

| Offset | Content |
|---|---|
| 0 | `"EDSQ"`, u16 version (2), u16 header size (48) |
| 8 | u64 masks of the patterns, kit slots and songs in the payload (the others: cleared patterns, no kit, the default songs) |
| 32 | the pattern playing, the song, flags (1: song mode, 2: a current kit), the globals' count |
| 36 | the project's name (8 bytes), u32 0 |
| 48 | the payload, compressed |

The payload: the patterns (LXR V3 pattern files, 3663 bytes each), the
kits (LXR kit files with OpenElixir-02's engine block, 266), the songs
(LXR song files, 72), the globals (`GLO.CFG`'s layout, 31) and the
current kit (the engine's); its size follows from the header. The codec
(`engine/Synth_LXR/src/lxr_lz.c`, the same in `tools/edsbundle.py`): LZ77
over the whole payload, sequences of `varint L, L literal bytes, varint
M - 4, varint D - 1` (a match of M bytes D back; LEB128 varints), the last
one literals only, nothing after it; the encoder is specified to the byte
(hash chains of 4 bytes, 64 candidates, the longest and nearest, one step
of lazy matching), so the converters write what the plugin saves. The
LXR's files are mostly default steps and repeat each other: the patterns
of a project compress to about 1 KB, the kits (their parameters) are most
of what's left. The plugin encodes in `save()` and decodes in `restore()`
(a damaged or cut chunk, or another version, is refused and the project
kept); `run()` only swaps the decoded project in.

## LXR projects as presets

`tools/lxr2preset.py` (Python 3, no dependencies) turns an LXR-02 /
OpenElixir-02 project folder into a presets bundle with one preset whose
state is the whole project (every pattern, kit and song) and whose control
values are the start kit and the sequencer's settings (Host mode, the
project's tempo for Internal mode, the start pattern or song):

```
tools/lxr2preset.py PROJDIR [-o BUNDLE] [--name NAME] [--pattern N | --song N]
                    [--snapshot DIR [--prog NNN] [--presets-dir PATH]] [-v]

tools/lxr2preset.py /path/to/PROJ01 --snapshot out --prog 101
# eDrumSynth-Easy-Yo.project.lv2, out/101-Easy Yo.zss
scp -r eDrumSynth-Easy-Yo.project.lv2 root@zynthian:/zynthian/zynthian-my-data/presets/lv2/
scp "out/101-Easy Yo.zss" root@zynthian:/zynthian/zynthian-my-data/snapshots/000/
```

Default start: the first pattern with steps; `--song N`: song mode with
song N. The start kit: the start pattern's kit, else kit 0, else the init
kit. `--snapshot`: a Zynthian snapshot with one eDrumSynth chain (MIDI
channel 10) loading the preset, at the project's tempo; start Zynthian's
transport to play. The snapshot also embeds the project as Zynthian's
plugin state (`lv2_state` in zs3-0's processor: `state.ttl`, the preset with
itself as subject, and a `manifest.ttl`; zynthian-ui's
`docs/snapshot-plugin-state.md`), so with Zynthian's plugin state support it
plays without the bundle installed; older Zynthians use the preset
reference. A real LXR project is 1-12 KB of state (5 KB for a project of
64 patterns and 64 kits; 0.4.1: 240-256 KB), the preset about 25 KB of TTL
(most of it the control values).

## Converting downloaded LXR packs

`tools/lxrpack2lv2.py` (Python 3, no dependencies) turns LXR packs as they
are downloaded (a vendor's kit pack, the factory SD card image: a `.zip`
file or its unpacked folder) into one presets bundle per pack:

```
tools/lxrpack2lv2.py [--out DIR] [--name NAME] [--project] [--list] [-v]
                     [--install HOST[:PATH] [--dry-run]] PACK...

tools/lxrpack2lv2.py --list ~/Downloads/Hrtl_LXR-02_DLC.zip     # what's in it
tools/lxrpack2lv2.py --out out ~/Downloads/*.zip ~/lxr/LXR_factory_SD_image_06.07
tools/lxrpack2lv2.py --out out --install root@zynthian.local ~/Downloads/Hrtl_LXR-02_DLC.zip
tools/lxrpack2lv2.py --out out --install nura:/home/jeff/.local/share/zynthian/my-data/presets/lv2 PACK
```

- It finds the project folders inside (folders holding `NN-*.PAT`,
  `NN-*.SND` or `NN-*.SNG`, any case, at any depth) and ignores macOS's
  copies (`__MACOSX`, `._*`), hidden files, the LXR's `TMP` folders and
  everything else (pictures, `PROJ.IDX`, firmware images).
- The bundle `DIR/eDrumSynth-<pack>.presets.lv2` (the pack's file or
  folder name, or `--name`) has a bank per project, named after it
  (`PRJ.NFO`, else the folder).
- A project with patterns gives a preset per pattern with steps, as the
  LXR and MDT list them: "NN NAME" (the pattern's number and name; an
  unnamed pattern, the LXR's default "LXR", is named after its kit). Each
  is self-contained: its state is the whole project (as `lxr2preset.py`),
  starting on that pattern (Host mode, the project's tempo, the kit it
  starts with), so any of them loads the project. Each preset carries the
  project (compressed: 1-12 KB, about 25 KB of TTL per preset with the
  control values).
  `--project` gives one preset per project instead (starting on its first
  pattern with steps).
- A project without steps (a kit pack) gives a preset per kit (as
  `snd2lv2.py`; placeholder kits left out).
- Zips are read as untrusted: only regular files with LXR file names, at
  most 64 KiB each (64 MiB, 20000 files per pack); members with absolute
  paths, `..`, drive letters, symlinks or encryption are skipped and
  reported; nothing is executed; the files are staged in a temporary
  folder that is removed afterwards.
- `--list` writes nothing; `-v` also lists what isn't converted (and kit
  values out of range, which keep the init kit's, as the engine does).
- `--install HOST[:PATH]` copies the bundles with rsync (else scp); PATH
  defaults to `/zynthian/zynthian-my-data/presets/lv2` (upstream
  Zynthian); nura's is `/home/jeff/.local/share/zynthian/my-data/presets/lv2`.
  Then refresh the presets (webconf, or restart the UI). `--dry-run`
  prints the commands.

The real packs (0.5.0; 0.4.1's uncompressed state in brackets): the DLC
pack (`Hrtl_LXR-02_DLC`: a project with 16 demo patterns and a kit
project) gives 32 presets in 2 banks (0.71 MB; 5.8 MB), the UNTZ kits pack
16 presets in 1 bank (0.40 MB; 5.5 MB), the factory SD card image 108
presets in 6 banks (2.1 MB; 15.7 MB: 62 kits and five projects with 4-16
patterns each, 46 pattern presets); with `--project` 17, 1 and 67
presets (0.31, 0.026, 1.2 MB; 0.6, 0.35, 2.6 MB). A project's state is
0.9-12 KB (the UNTZ project, 64 patterns and 64 kits: 5.0 KB, 256 KB
before); the rest are control values (about 18 KB of TTL per preset) and
the kit presets. Pack bundles aren't shipped (third party content).

## Audio

The engine renders 64-frame blocks of 16 bit stereo when the output needs
them, at the host's rate from 44.1 to 96 kHz (48 kHz on the device): its
rate is a run-time value, and the steps the LXR tuned for 44.1 kHz (EGs,
transient samples, filters, decimation, the FX bus' fixed coefficients and
longest delay, the limiter) follow it, so it sounds as at 44.1 kHz
(measured per voice and feature: `PLAN.md` §17; what remains: the noise
and the highest oscillators alias less, EG curves within 1 % at 88.2 / 96
kHz). At 44.1 kHz the output is the LXR engine's, bit exact. At 48 kHz /
960 frames per period that is 15 engine blocks per period. At other rates
(below 44.1 or above 96 kHz) the engine runs at 44.1 kHz and a polyphase
FIR resampler (`src/resampler.c`: Kaiser windowed sinc, 48 taps per
phase, interpolated phases for odd rates) converts its output.
While nothing sounds the engine skips its blocks (after a second of
silence: MDT's silence skipping), so an idle instance costs about 5 % of
a playing one.
`run()` does no allocations, locks, file I/O or libm calls of its own and
sets an engine parameter only when its port's rounded value changed.

## Build, test, install

Needs a C compiler, CMake (3.16 or newer), Ninja or make and the LV2
headers (`lv2-dev`). Everything else is in this directory (the engine is a
copy: `engine/Synth_LXR/ORIGIN.md`) and in `../common` (the generator's TTL
helpers `ttl.h` and the render test host `testhost/`, shared with the other
plugins of this repository).

```
cmake -B build -G Ninja
cmake --build build
ctest --test-dir build
cmake --install build --prefix /usr      # /usr/lib/lv2/edrumsynth.lv2
```

`build/edrumsynth.lv2/` is a complete bundle (`LV2_PATH=$PWD/build`). No
architecture flags in CMake: CFLAGS from the build decide.

Tests (`ctest`; the validators are skipped when not installed):

- `ttl_regenerate`: `edrumsynth.lv2/*.ttl`, `src/ports.h` and
  `tools/edrumsynth_ports.json` as committed equal the generator's output. They are generated by `tools/gen_ttl.c`
  (linked with the engine) and committed, because cross builds can't run
  it; after a change to the generator, the engine's tables or the
  widget's layout run `cmake --build build --target regenerate` (with
  Python 3 it also rewrites `tools/page_order.txt` from the widget).
- `factory_regenerate` (with Python 3): `edrumsynth.lv2/patterns.ttl` and
  `tools/factory_patterns.manifest.ttl` as committed equal
  `tools/make_factory.py`'s output.
- `pages` (with Python 3): Zynthian's controller pages in the widget's
  order: [Page order](#page-order-the-widgets-order).
- `symbols_frozen`: every symbol in `tests/symbols.txt` still exists.
- `sord_validate`, `lv2_validate`: the bundle against the LV2 specs (with
  `../common/zynthian-schema.ttl`).
- `lv2lint`: warnings are errors (notes remain: no units, no port comments,
  version 0.x).
- `render`: a minimal host (`tests/render_test.c` on
  `../common/testhost`: dlopen + `lv2_descriptor`, urid:map, no lilv). At
  44.1 kHz the plugin equals the engine driven directly (bit exact) for host
  blocks of 1 to 4096 frames; every engine on every slot (with values on
  that engine's controls) equals the engine switched with
  `lxr_engine_set_engine()` and set to the same values, also for switches
  while playing; the inactive engine groups' controls change nothing; Kit
  mode ignores the channel, Multi mode plays channel 10 as the kit and
  channels 1-7 at the note's pitch (an octave up = twice the frequency),
  as the engine triggered directly; a track's note 60 + k on its channel
  renders exactly as its kit note with the slot's tuning k semitones up
  (coarse, FM Freq, Mod Osc Freq 1 / 2 as the engine moves them; every
  engine on every track, also limited at the range's ends: the converter's
  tuning folds); at 48 kHz blocks of 1, 64, 333, 480,
  960, 1001 and 4096 frames give the same signal, no NaN or clipping; at
  48, 88.2 and 96 kHz the plugin is the engine run at that rate (bit
  exact), and the kit scenario's level in every 10 ms (above -40 dBFS,
  without a hit's start) is within 1.5 dB of 44.1 kHz's; the bass drum's
  pitch and level at 22.05 to 192 kHz match 44.1 kHz (0.1 % where the
  engine runs at the rate, 1 % resampled; 0.5 dB); a second instance is refused; LXR CC: off, CCs and NRPNs change
  nothing; on, they render bit exact as the engine driven by
  `lxr_engine_midi_cc()` (several host blocks, several channels), the
  engine selection NRPN changes nothing. It prints the CPU time per sample.
- `presets` (with Python 3): every factory preset sets exactly the kit
  controls, in range, and renders as the engine set up with its values
  ("Init" as the defaults); synthetic kits (a `/SYNTHKITS` tree with a bank
  folder, engine blocks, an LXR kit without one, an older short kit, a
  placeholder and a non-kit file) converted by `tools/snd2lv2.py`: each
  preset renders bit exact as the engine with the kit loaded directly
  (`lxr_engine_load_kit_engines()`). `sord_validate_converted` validates
  the converted bundle.
- `converter` (with Python 3; `tests/converter_test.py`): synthetic LXR
  projects written by the test (patterns V1-V3, songs with end and loop,
  kits with and without the engine block, a short kit): the parser, the
  mapping per feature against the expected zynseq events, the ZS3s and
  songs, the hybrid layout (tuning folds per pattern and in locks, a
  melodic track's and a polyrhythmic track's chains and columns, the
  hi-hat slot's two tracks, `--track-chains all` / `none`, song-only
  patterns); the snapshot's keys against zynthian-ui's
  `zynthian_state_schema.py` (`ZYNTHIAN_UI`, default
  `~/bastel/github/zynthian-ui`), and the zynseq JSON through the real
  `libzynseq.so` (`setState`, `getState`, compared; `EDS_LIBZYNSEQ` or
  zynthian-ui's build folders; the library is loaded in a child process
  without `init()`, so no JACK client), each skipped when not there.
- `sequencer` (`tests/seq_test.c`): the ported sequencer on the engine
  against the trigger blocks the LXR's timing gives (steps, flams, shift,
  probability, polymeter, shuffle, mutes, pattern switch, songs, locate),
  locks and kits per pattern; the plugin bit exact against the engine's
  sequencer driven the same way (host transport: start, tempo change,
  locate, stop, MIDI alongside; Internal; Off; a restore while running),
  48 kHz onsets, the panel ports, the state round trip, the kit controls'
  rules; CPU with the sequencer playing.
- `project_preset` (with Python 3): synthetic LXR projects converted by
  `tools/lxr2preset.py`: the chunk is the engine's, the preset plays bit
  exact as the engine with the project read from the files;
  `sord_validate_project`; `lilv_preset` (with lilv): the preset restored
  through lilv as jalv does.
- `factory_patterns` (with lilv; `tests/factory_test.c`): every preset of
  the bank "Factory Patterns" loaded through lilv as jalv does and played
  at 48 kHz from the host's transport at its tempo, each pattern in turn:
  no NaN, peak above -20 dBFS and below full scale, every track triggers,
  every pattern plays (`factory_test BUNDLE WAV_DIR` writes each as a
  WAV). `pack_converter` also checks the styles' kits map back to their
  controls and that they use locks, flams, shift, probability, step notes,
  shuffle, track lengths, a kit per pattern and songs.
- `rates` (with Python 3; `tests/rate_eval.c`, `tests/check_rates.py`):
  the engine at 48, 88.2 and 96 kHz against 44.1 kHz, per voice and
  feature: oscillator and FM pitch, amp EG attack and decay, the mod EG's
  pitch sweep, the transient samples' length at three pitches, the snap's
  pitch integral, LFO rates (free, synced), filter gains (LP, BP, HP,
  resonance), decimation rates, the delay's echo times, the limiter's
  recovery, the DJ filter, the distortion, the snare's noise (the table:
  `PLAN.md` §17).
- `silence_skip`: the engine with and without MDT's silence skipping
  (`LXR_SKIP_SILENCE` 1 / 0; the drum engine on every slot, every FX type,
  the DJ filter, the decimation): the same output.
- `pack_converter` (with Python 3; `tests/pack_test.py`): synthetic packs
  (a folder and its zip with `__MACOSX`, `._` files, a TMP folder, nested
  folders; a project with patterns, a kits-only one; a malicious zip with
  `..`, absolute, drive-letter and symlink members, oversized ones):
  `tools/lxrpack2lv2.py`'s bundles (the project preset's state and ports
  as `lxr2preset.py`'s, the pattern presets, the kit presets as
  `snd2lv2.py`'s; zip = folder; unsafe members skipped and reported,
  nothing written outside the output); `sord_validate_pack`, `lilv_pack`
  (the project preset restored through lilv).
- `widget`, `widget_installed` (with Python 3; `tests/widget_test.py`): the
  bundle in the build tree and installed (`install_bundle`: `cmake
  --install` to a DESTDIR): the widget files are there, `edrumsynth_uw` is
  `third_party/uniwidgets` with only the imports renamed; the module
  imported as zynthian does (by path), in `python3 -I -S` with tkinter
  blocked: without a uniwidgets it runs on `edrumsynth_uw` (every module
  from the bundle, none named `uniwidgets`, no tkinter) and `zw.export`
  gives its placeholder class for the `EDrumSynth` declaration; imported
  again it reuses the copy, a bundle with another `PIN` loads its own; an
  installed uniwidgets with API 0.9 is preferred, with API 0.1, 1.0 or
  broken the copy is used; without both the import fails with
  `ImportError`. `uniwidgets_pin` (with `-DEDS_UNIWIDGETS_DIR=<uniwidgets
  checkout>`): the copy is the `PIN` commit's.
- `lz`, `lz_python` (`tests/lz_test.c`; with Python 3
  `tests/codec_test.py`): the project state's codec
  (`engine/Synth_LXR/src/lxr_lz.c`): round trips (empty, short, runs,
  random, periodic, LXR-like projects) within its bound; every cut and an
  appended byte refused; damaged (bytes changed, inserted, removed) and
  random input refused or decoded without writing past the output; the
  Python codec (`tools/edsbundle.py`) writes the same bytes as the C one,
  and the two refuse or decode damaged input alike.
- `resampler`: sines through the resampler (44.1 -> 48, 47.999, 96, 32
  kHz): gain, phase, and the rest (aliasing, images, noise) below -80 dB.

The tests don't run jalv or anything that creates a JACK client.

## Packaging

### Zynthian package

eDrumSynth is packaged for zynthian's package catalog
([zynthian-packages](https://github.com/zynthian/zynthian-packages), webconf
*Library → Packages*): `../package/Plugins/eDrumSynth/` (`info.yml`, the
script `eDrumSynth.sh` with the catalog's `zynpackage_lib.sh`, type
`lv2_plugin`, and the screenshot), which downloads
`edrumsynth-lv2-<x86_64|arm64>.tar.gz` from this repository's release
`edrumsynth-vX.Y.Z` and unpacks `edrumsynth.lv2/` into
`zynthian-plugins/lv2`: the plugin, its presets, its zynthian widget with
the help page and the widget's private uniwidgets
([The zynthian widget](#the-zynthian-widget)). Nothing else is installed.
How it is built, checked and released, and how the catalog PR is made:
[../PACKAGING.md](../PACKAGING.md).

### CI and releases

`../.github/workflows/build.yml` builds and tests eDrumSynth in Debian trixie
on x86_64 and arm64 runners (`../tools/package.sh`,
`../tools/check-bundles.py`) for every change to `lxrdrums/`, `common/` or
the packaging, publishes the archives as the rolling `latest` prerelease
from `main`, and as a release for each tag `edrumsynth-vX.Y.Z` (eDrumSynth's
own tags: the other plugins of the repository get theirs; the tag must equal
the CMake version and `package/`'s `VERSION`). arm64 builds use
`-DEDRUMSYNTH_AARCH64_CPU=cortex-a72` (Raspberry Pi 4 and 5); without it the
build's own flags apply.

### nura

`tools/mktarball.sh [--worktree] [OUTDIR]` writes
`edrumsynth-VERSION.tar.gz` (HEAD, or the working tree; `lxrdrums/` and
`common/`) and its sha512sum line; `packaging/APKBUILD` is the draft recipe for nura-builds
(`aports/lv2/edrumsynth-lv2/`, `arch="all"`, CMake, ctest in `check()`).

## Licence

eDrumSynth is free software under the GNU General Public License version 3
only (GPL-3.0-only): `../LICENSE` (the text), `../NOTICE` (the summary for
the repository). The engine (`engine/Synth_LXR/`) is a modified copy of the
LXR V2 firmware by Erica Synths (through OpenElixir-02 and
MicroDexed-touch: `engine/Synth_LXR/ORIGIN.md`), whose licence adds terms
under GPL-3.0 section 7 (`engine/Synth_LXR/NOTICE.md`) that bind eDrumSynth
and its modified versions too:

- **Names**: no rights in "Erica Synths", "LXR", "LXR-02" or their logos.
  eDrumSynth's names (plugin, bundle, presets, packages) don't use them;
  "LXR" appears only to say where the engine and the file formats come
  from. eDrumSynth is not affiliated with or endorsed by Erica Synths.
- **Modified versions are marked**: eDrumSynth has its own name, its
  engine changes are marked `LV2:` in the sources and listed in
  `ORIGIN.md`, and the plugin's TTL says it is a modified version
  (`doap:description`). A fork must keep such marks and must not present
  itself as Erica Synths firmware.

Every source file of ours carries an `SPDX-License-Identifier: GPL-3.0-only`
line (the generated TTL and `src/ports.h` too). The TTL has `doap:license
<https://spdx.org/licenses/GPL-3.0-only>`, `doap:maintainer` and the
`doap:description` above. The factory presets (kits and pattern presets) are
made here and are GPL-3.0-only as the plugin; no third-party kits or
projects are shipped (the converters turn your own into presets).

## Changes in 0.5.2

- The FX bus' RAT distortion can't drone any more: its feedback (FX P2) is
  limited to half the loop gain at which it becomes a free running
  oscillator. Stock (and on the LXR firmware), feedback x op-amp gain
  above about 48 (the gain is 1 + 2304 x drive; e.g. drive 64 with feedback 8 of 127,
  or the factory SD card's "Hrtlevel" kit Napalm: drive 127, feedback 104)
  made it a 0.6-1.4 kHz tone at about -4 dBFS that never stopped until the
  parameters changed. Full feedback still colours the sound. Kits with RAT
  feedback sound different. render_test checks that the RAT goes silent
  after a hit for such settings. (Behaviour on a real LXR: still to check.)

## Changes in 0.5.1

- Zynthian's controller pages come in the order of the zynthian widget, a
  page per encoder group of the widget, its controls in the widget's order
  (so zynthian's knobs and pages line up with what the widget shows and
  highlights): voice by voice Mix, Osc, Amp EG, Filter, Transient, Mod EG,
  FM, Noise, Mod Osc (2 pages: MOD OSC, MOD WAVE), LFO, then Velocity and
  Rate / Out; FX Bus, Master; the sequencer. `lv2:displayPriority` is
  generated from the widget's layout (`tools/page_order.py` ->
  `tools/page_order.txt` -> `tools/gen_ttl.c --order`); the `pages` test
  checks it: [Page order](#page-order-the-widgets-order).
- Groups: the voices' sample rate and audio out (the widget doesn't show
  them) moved from Mix into a group of their own, *Voice* Rate / Out, at
  the voice's end (Mix is now the widget's MIX: engine, volume, pan,
  drive). The sequencer's input groups as the widget's SEQ page: Seq
  Transport (mode, play, edit page, edit step), Seq Step, Seq Step Locks,
  Seq Track (edit track, length, Euclid steps and rotation), Seq Mutes,
  Seq Pattern (edit pattern, pattern), Seq Kit / Song (kit, song, kit
  autoload, song mode; new), Seq Groove (shuffle, tempo; new), Seq Step
  Buttons, Seq Actions (the triggers); Seq Select is gone. 105 pages
  (104).
- Port indices, symbols, ranges, labels and which ports are saved are
  unchanged (presets, snapshots and MIDI learn keep working); only the
  page names and order change. A snapshot that remembers a controller
  page by its position may open another page.
- The port map (`tools/edrumsynth_ports.json`) has each port's priority
  and the groups.
- No change to the DSP or the state.

## Changes in 0.5.0

- The project state (the LV2 state property `#project`, an `atom:Chunk`)
  is version 2: the header as before, the patterns, kits, songs, globals
  and the current kit compressed with a small LZ77 codec of the plugin's
  own (`engine/Synth_LXR/src/lxr_lz.c`, the same in `tools/edsbundle.py`;
  no new dependencies): [the project state](#the-project-state). A
  converted LXR project of 64 patterns and 64 kits is 5 KB instead of
  256 KB (its preset 25 KB of TTL instead of 360 KB), a factory style
  0.4-0.6 KB instead of 8 KB, converted packs (a preset per pattern) an
  eighth to a fourteenth of their size.
- Version 1 states (presets and snapshots saved by 0.3.0-0.4.1, packs
  converted by them) are not read any more: the plugin logs "an older or
  unknown project version" and keeps its project (the controls still
  load). Convert LXR projects and packs again; the factory presets are
  regenerated.
- The state is encoded in `save()` and decoded in `restore()` (outside
  `run()`, which still only swaps the prepared project in); damaged or cut
  states are refused.
- Tests: `lz` (`tests/lz_test.c`: round trips, cuts, damaged and random
  input), `lz_python` (`tests/codec_test.py`: the Python codec, the same
  bytes as the plugin's, damaged input refused or decoded alike); the
  state test refuses a cut chunk and a version 1 header.
- No change to the DSP or the ports.

## Changes in 0.4.1

- The bundle carries its zynthian widget: `zynthian_widget_edrumsynth.py`
  (the uniwidgets declaration, until now in the uniwidgets repository's
  `edrumsynth-zyngui.lv2`) and its help page, declared in `manifest.ttl`
  (`<URI#zyngui>`, a `zyngui:widget`), with a private copy of uniwidgets'
  Tk runtime (`edrumsynth_uw/`): [The zynthian widget](#the-zynthian-widget).
- The TTL: `doap:description` (based on the LXR firmware, modified, not
  affiliated), SPDX lines; root `LICENSE` and `NOTICE`.
- No change to the DSP, the ports or the presets.

## Changes in 0.4.0

- The All Drums kit's FM bell (the cymbal slot) is softer and shorter (FM
  amount 45, decay 35, volume 70, low-pass 90), and so are the bells in the
  Electro and Polyrhythm styles built on it (about 11 dB lower RMS: they
  rang over the other voices).
- The engine runs at the host's rate from 44.1 to 96 kHz, sounding as at
  44.1 kHz (its rate a run-time value: `engine/Synth_LXR/ORIGIN.md`,
  `PLAN.md` §17); the resampler only for other rates. At 48 kHz the output
  is no longer the 44.1 kHz engine resampled, but the same sound within
  the measured tolerances.
- The engine synced with MicroDexed-touch: silent voices are not rendered
  and silent blocks are skipped (desktop, 48 kHz: idle 195 -> 7 ns per
  sample, playing 196 -> 92); the noise of the snare, cymbal and hi-hat
  engines draws other random numbers than 0.3.2's (the same noise).
- Desktop CPU (x86_64, ns per output sample, median of 5): 44.1 kHz idle
  182 -> 10, playing 186 -> 95; 48 kHz idle 195 -> 7, playing 196 -> 92.
- Factory pattern presets (bank "Factory Patterns", 8 styles, each with a
  variation: [Factory pattern presets](#factory-pattern-presets)),
  generated by `tools/make_factory.py`; installed with the bundle.
- `tools/lxrpack2lv2.py`: downloaded LXR packs (zip or folder) as preset
  bundles ([Converting downloaded LXR packs](#converting-downloaded-lxr-packs));
  the project and bundle code shared in `tools/edsbundle.py` (with
  `lxr2preset.py`, whose output is unchanged).

## Changes in 0.3.2

- Seven outputs `seq_out_len_bd` .. `seq_out_len_hho` (ports 418-424, in
  Seq Positions): each track's length in the edited pattern, so a grid can
  shade every row past its own length (only the edited track's length was
  shown before). Indices and symbols before them unchanged.

## Changes in 0.3.1

- The panel's edit ports (selection, the selected step's fields, locks,
  track length and Euclid, step buttons, actions, the edited pattern's
  shuffle; 40 ports) are `pprops:notAutomatic`, so hosts don't save and
  restore them: Zynthian's snapshots and ZS3s (zynthian-ui honours the
  property) would otherwise write their stored values into whatever is
  selected after the preset's state. The settings (mode, play, tempo,
  pattern, song, kit autoload, mutes) stay saved. The port map marks them
  `"saved": false`; `lxr2preset.py` stores only the saved ones.
- `lxr2zynthian.py`'s snapshots switch the plugin's own sequencer off
  (`seq_mode` Off): zynseq plays the patterns there.

## Changes in 0.3.0

- The LXR's sequencer (OpenElixir-02's, `engine/Synth_LXR/ORIGIN.md`):
  ticked before each engine block, following the host's transport or its
  own tempo; MIDI as before.
- 109 panel controls (`seq_*`, indices 309-417: 54 inputs, 55 outputs)
  after the others: the existing indices and symbols are unchanged; the
  port map has `panel_ports` and `project`.
- LV2 State (`state:interface`): the project as one chunk.
- A kit the sequencer loads or a restored state's is the sound until a
  control changes (the controls act when they change; without the
  sequencer as in 0.2.0).
- `tools/lxr2preset.py`: LXR projects as presets (and snapshots) the
  plugin plays.

## Changes in 0.2.0

- The LXR CC switch (`master_lxr_cc`, Master group, off by default): CCs
  and NRPNs to the engine as the LXR's MIDI implementation. A new port
  (index 308) after the others: the existing indices and symbols are
  unchanged.
- The port map has `lxr_cc_port`.
- `tools/lxr2zynthian.py` and `tools/lxrformat.py`: LXR projects as
  Zynthian snapshots (tools only: not installed with the plugin). Its
  hybrid layout (eDrumSynth on channel 10 with tuning folds, MIDI track
  chains where needed) came after the phone test, without a plugin change.

## Changes in 0.1.0

- Engines per voice slot (`<voice>_mix_engine`), the engine groups Mod EG,
  FM, Noise and Mod Osc per voice, Velocity its own group.
- MIDI Mode Kit / Multi (`master_midi_mode`), the overall sample rate
  (`master_sample_rate`, parameter 114, in kits).
- Factory presets, `tools/snd2lv2.py`, `tools/edrumsynth_ports.json`.
- Symbols renamed (the engine specific parameters, now in the engine
  groups): `<bd,t1,t2,sd>_mod_eg_decay` -> `_modeg_decay`, `_mod_eg_slope`
  -> `_modeg_slope`, `_mod_pitch_amount` -> `_modeg_pitch`;
  `sd_osc_noise_freq` -> `sd_noise_freq`, `sd_osc_noise_mix` ->
  `sd_noise_mix`, `sd_ampeg_repeat` -> `sd_noise_repeat`, `cy_ampeg_repeat`
  -> `cy_modosc_repeat`. All other 0.0.1 symbols are kept (with the same
  meaning for the stock engines); 84 are new. Port indices changed.

## Open decisions

- Kit morph (a second kit as LV2 state), the LO / HI outputs, a note map
  control.
- The sequencer's patch properties (`SEQUENCER_PLAN.md` §6), saving its
  project with Zynthian snapshots.
- FX param 1-4 names (one meaning per FX type, static ports).
- Zynthian enabling: an `engine_config.json` default (`"JV/eDrumSynth"`,
  `ENABLED`, `CAT: "Percussion"`).
