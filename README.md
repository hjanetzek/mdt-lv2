# mdt-lv2

MicroDexed-touch's sound engines as LV2 plugins, made for
[zynthian](https://zynthian.org) and small ARM devices. Each plugin is a
directory with its own README and plan; the roadmap and the conventions:
[PLAN.md](PLAN.md).

## Plugins

### [eDrumSynth](lxrdrums): synthesized drums, the open-source LXR drum engine as an LV2 instrument

Six synthesized voices on seven tracks (bass drum, two toms, snare, cymbal, closed and open hi-hat), each voice slot running any of four engines (drum, snare, cymbal, hi-hat), an FX bus (distortion, ring modulator, compressor, delay), DJ filter and limiter. Play it from zynseq or any MIDI (General MIDI drum map, or one channel per track). Factory kits and pattern presets are included; the zynthian widget shows the voices with audition pads, their pages and the FX, with a help page. Optional: the LXR's own step sequencer, to play LXR projects. Converters for your own LXR kits and projects are in the source repository. Based on the open-source LXR V2 firmware by Erica Synths (through OpenElixir-02 and MicroDexed-touch), modified; not affiliated with or endorsed by Erica Synths. One eDrumSynth per chain.

![eDrumSynth's zynthian widget](lxrdrums/docs/1-zynthian-tk.png)

Details: [lxrdrums/README.md](lxrdrums/README.md). On zynthian (vangelis / tomita) it installs from
webconf's package catalog (*Library → Packages*): [PACKAGING.md](PACKAGING.md).

### [mTrio and mAnalog](va): MicroDexed-touch's Trio and Analog synths

Not packaged yet: [va/README.md](va/README.md).

## Licence

GPL-3.0-only ([LICENSE](LICENSE)); the summary, with the additional terms of the LXR firmware that
eDrumSynth's engine comes from: [NOTICE](NOTICE).
