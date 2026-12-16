#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Hannes Janetzek
"""eDrumSynth's factory pattern presets: drum patterns in common styles,
each with kits made for it, written as LXR projects and turned into presets
whose state is the project (the plugin's sequencer plays them).

  make_factory.py [BUNDLE_DIR] [MANIFEST_SNIPPET] [--project-dir DIR]
                  [--snapshot DIR [--prog NNN]]

Writes BUNDLE_DIR/patterns.ttl (default: ../edrumsynth.lv2 next to this
script; the factory kits read from its presets.ttl, or --presets): the bank "Factory Patterns" and a preset per style, its state
the style's project (its patterns, kits and a song), its port values the
first pattern's kit and the sequencer's panel (Host mode: the host's
transport plays it, the style's tempo for the Internal mode); and
MANIFEST_SNIPPET (default: factory_patterns.manifest.ttl here), the
presets' manifest entries, which tools/gen_ttl.c appends to manifest.ttl.
Both are generated and committed (as the TTL), and a test regenerates and
diffs them: `cmake --build build --target regenerate` runs this, then
gen_ttl.

Everything here is made here (GPL-3.0-only as the plugin): the kits start
from the factory kits (Init, Two Snares, All Drums: presets.ttl) with
settings by parameter, the patterns are written in code.

--project-dir DIR also keeps the LXR project folders (DIR/<style>/: the
LXR's own file formats, e.g. for the LXR or MDT). --snapshot DIR writes a
Zynthian demo snapshot per style (NNN-Style.zss: one eDrumSynth chain on
MIDI channel 10 loading the style's preset, the style's tempo; not
committed content).

Python 3, no dependencies; shares edsbundle.py, lxrformat.py, snd2lv2.py
and lxr2preset.py's snapshot writer.
"""
import argparse
import os
import re
import shutil
import sys
import tempfile

sys.dont_write_bytecode = True     # no __pycache__ next to the tools
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import edsbundle  # noqa: E402
import lxrformat as lxr  # noqa: E402
import snd2lv2  # noqa: E402

BD, T1, T2, SD, CY, HHC, HHO = range(7)
BANK_LABEL = "Factory Patterns"
BANK_FRAGMENT = "bank_patterns"
VELOCITY = {"X": 127, "x": 105, "o": 80, "g": 40, "-": 25}
FLAMS = {1: 0, 2: 1, 3: 2, 4: 3, 6: 4, 8: 5}     # hits per step -> the flam index


def lock_number(param):
    """a parameter lock's number (the LXR's MIDI numbering, lxrformat.py):
    CC n = parameter n - 1, above 127 the NRPN: parameter n"""
    if param < 127:
        return param + 1
    if param >= 128:
        return param
    raise ValueError("parameter 127 can't be locked")


class Pattern:
    """an LXR pattern being written: steps per track, lengths, shuffle, kit"""

    def __init__(self, m, name, length=16, kit=0, shuffle=0):
        self.m = m
        self.name, self.kit, self.shuffle = name, kit, shuffle
        self.steps = [[[0, 100, lxr.DEFAULT_NOTE, lxr.NO_LOCK, 0, lxr.NO_LOCK, 0, lxr.SHIFT_NONE << 4]
                       for _ in range(lxr.STEPS)] for _ in range(lxr.TRACKS)]
        self.main = [[0] * 4 for _ in range(lxr.TRACKS)]
        self.lengths = [length] * lxr.TRACKS

    def hit(self, track, step, vel=105, prob=100, note=lxr.DEFAULT_NOTE, locks=(), flam=1, shift=0):
        s = self.steps[track][step]
        s[0], s[1], s[2] = 0x80 | vel, prob, note
        for k, (symbol, value) in enumerate(locks):
            p = self.port(symbol)
            s[3 + 2 * k], s[4 + 2 * k] = lock_number(p["param"]), int(value) + p["offset"]
        s[7] = (shift + lxr.SHIFT_NONE) << 4 | FLAMS[flam]
        self.main[track][step // 16] |= 1 << (step % 16)
        return self

    def row(self, track, text, **kw):
        """hits from a string, a step per character ('|' and spaces
        ignored): X x o g - velocities 127 105 80 40 25, '.' none"""
        steps = [c for c in text if c not in "| "]
        for i, c in enumerate(steps):
            if c in VELOCITY:
                self.hit(track, i, VELOCITY[c], **kw)
        return self

    def length(self, track, n):
        self.lengths[track] = n
        return self

    def port(self, symbol):
        return next(p for p in self.m["ports"] if p["symbol"] == symbol)

    def data(self):
        return lxr.pack_pattern(self.name, 3, self.steps, self.main, self.shuffle, self.lengths, self.kit)


def euclid(hits, steps, rotate=0):
    """hits spread evenly over steps (Bjorklund's pattern), rotated"""
    pattern = [(i * hits) % steps < hits for i in range(steps)]
    return [pattern[(i - rotate) % steps] for i in range(steps)]


# ---- kits ----

def factory_kits(path):
    """the factory presets' port values (presets.ttl: Init, Two Snares,
    All Drums: every kit port)"""
    with open(path, encoding="utf-8") as f:
        text = f.read()
    kits = {}
    for block in re.split(r"\n(?=<[^>]*#preset_)", text)[1:]:
        name = re.match(r"<[^#]*#preset_([a-z_]+)>", block).group(1)
        kits[name] = {s: float(v) for s, v in re.findall(r'lv2:symbol "([a-z0-9_]+)" ;\s*pset:value (-?[0-9.]+)', block)}
    return kits


def kit_from_values(m, values):
    """port values -> (the kit's parameters, the slots' engines): each
    parameter from the port of its slot's engine (as the plugin sends them)"""
    params, _ = edsbundle.init_kit(m)
    params = bytearray(params)
    names = m["engines"]
    engines = [int(values[s["engine_port"]]) for s in m["slots"]]
    for p in m["ports"]:
        if not p["kit"] or p["type"] != "param":
            continue
        if p["slot"] is not None and names[engines[p["slot"]]] not in p["engines"]:
            continue
        v = int(round(values[p["symbol"]]))
        if not p["min"] <= v <= p["max"]:
            raise ValueError("%s = %d: out of range %d..%d" % (p["symbol"], v, p["min"], p["max"]))
        params[p["param"]] = v + p["offset"]
    return bytes(params), engines


class Kit:
    def __init__(self, name, base, settings):
        self.name, self.base, self.settings = name, base, settings


# ---- the styles ----

class Style:
    def __init__(self, slug, name, bpm, comment, level=1.0):
        # level: every voice's volume scaled (the styles' loudness evened
        # out, headroom below the LXR's limiter)
        self.slug, self.name, self.bpm, self.comment, self.level = slug, name, bpm, comment, level
        self.patterns = []
        self.kits = []
        self.song = None


def styles(m):
    """every style: its patterns (pattern 0 starts), kits, song"""
    out = []

    def pat(name, **kw):
        return Pattern(m, name, **kw)

    # House: four on the floor, the open hi-hat on the off-beats, a clap
    # (tom 2 as the snare engine with EG repeats) on 2 and 4; B: a tom fill
    # and a crash
    s = Style("house", "House", 124, "four on the floor, off-beat open hi-hat, clap on 2 and 4; B: tom fill, crash", level=0.7)
    s.kits.append(Kit("HOUSE", "two_snares", {
        "bd_osc_coarse": -31, "bd_ampeg_decay": 30, "bd_modeg_pitch": 50, "bd_modeg_decay": 22, "bd_mix_drive": 75,
        "t1_osc_coarse": -14, "t1_ampeg_decay": 20, "t1_mix_pan": -25,
        # the clap 909-like: pure noise, brighter, three repeats, a short tail
        "t2_noise_mix": 127, "t2_noise_freq": 115, "t2_noise_repeat": 3, "t2_ampeg_decay": 14,
        "t2_filter_cutoff": 88, "t2_filter_resonance": 15, "t2_modeg_pitch": 0, "t2_mix_volume": 100, "t2_mix_pan": 0,
        "sd_osc_coarse": -10, "sd_ampeg_decay": 6, "sd_mix_volume": 70, "sd_mod_vel_vol": 1,
        "cy_ampeg_decay": 90, "cy_mix_volume": 75, "cy_mix_pan": 20,
        "hh_ampeg_decay_closed": 4, "hh_ampeg_decay_open": 22, "hh_mix_volume": 95, "hh_mix_pan": -12,
        "hh_mod_vel_vol": 1, "hh_filter_cutoff": 110,
    }))
    a = pat("HOUSE A")
    a.row(BD, "X...X...X...X...")
    a.row(T2, "....x.......x...")
    a.row(HHC, "o...o...o...o..g")
    a.row(HHO, "..x...x...x...x.")
    a.row(SD, "...........g....")
    b = pat("HOUSE B")
    b.row(BD, "X...X...X...X...")
    b.row(T2, "....x.......x.x.")
    b.row(HHC, "o...o...o.......")
    b.row(HHO, "..x...x...x.....")
    b.row(CY, "o...............")
    for i, n in ((12, 67), (13, 64), (14, 60), (15, 55)):
        b.hit(T1, i, 100 if i % 2 else 115, note=n)
    s.patterns += [a, b]
    s.song = [0, 0, 0, 1]
    out.append(s)

    # Techno: "untz": a dry, punchy four-on-the-floor kick, the open hi-hat
    # on every off-beat, quiet 16th ghost hats with probabilities, a light
    # clap on 2 and 4, tom accents with parameter locks; no cymbal; B: the
    # open hats' filter opened step by step by locks, a kick pickup
    s = Style("techno", "Techno", 132, "untz: punchy four-on-the-floor kick, off-beat open hi-hat, ghost 16ths "
              "with probability, clap; locks; B: an open hi-hat filter sweep by locks", level=0.75)
    s.kits.append(Kit("TECHNO", "init", {
        "bd_osc_coarse": -31, "bd_ampeg_decay": 22, "bd_modeg_pitch": 55, "bd_modeg_decay": 18, "bd_mix_drive": 95,
        "bd_mix_volume": 127,
        "t1_osc_coarse": -12, "t1_ampeg_decay": 10, "t1_modeg_pitch": 30, "t1_mix_pan": 30, "t1_mix_volume": 75,
        "t2_osc_coarse": -24, "t2_ampeg_decay": 12, "t2_mix_pan": -30, "t2_mix_volume": 75,
        "sd_ampeg_decay": 10, "sd_noise_mix": 110, "sd_mix_volume": 70,
        "cy_mix_volume": 0,
        "hh_ampeg_decay_closed": 3, "hh_ampeg_decay_open": 18, "hh_mod_vel_vol": 1, "hh_mix_volume": 105,
    }))
    a = pat("TECHNO A")
    a.row(BD, "X...X...X...X...")
    a.row(HHO, "..X...X...X...X.")
    for i in range(1, 16, 2):
        a.hit(HHC, i, 50, prob=70)
    a.row(SD, "....o.......o...")
    a.hit(T1, 3, 80, locks=[("t1_osc_coarse", -5)])
    a.hit(T1, 11, 80, locks=[("t1_osc_coarse", -9)])
    a.hit(T2, 7, 75).hit(T2, 15, 60, prob=50)
    b = pat("TECHNO B")
    b.row(BD, "X...X...X...X.x.")
    for n, i in enumerate((2, 6, 10, 14)):
        b.hit(HHO, i, 127, locks=[("hh_filter_cutoff", 70 + 15 * n)])
    for i in range(1, 16, 2):
        b.hit(HHC, i, 55, prob=80)
    b.row(SD, "....o.......o..o")
    b.hit(T1, 3, 80, locks=[("t1_osc_coarse", -2)]).hit(T2, 10, 75)
    s.patterns += [a, b]
    s.song = [0, 0, 0, 1]
    out.append(s)

    # Breakbeat: two bars of syncopated kick and snare with ghost notes
    # (velocity to volume on the snare); B: a fill with toms and a crash
    s = Style("breakbeat", "Breakbeat", 172, "two bars, syncopated kick and snare, ghost notes by velocity; "
              "B: tom fill, crash", level=0.72)
    s.kits.append(Kit("BREAKS", "init", {
        "bd_osc_coarse": -28, "bd_ampeg_decay": 24, "bd_modeg_pitch": 55, "bd_trans_wave": 6, "bd_trans_volume": 40,
        "sd_osc_coarse": -12, "sd_ampeg_decay": 16, "sd_noise_mix": 75, "sd_mod_vel_vol": 1, "sd_mix_volume": 120,
        "t1_osc_coarse": -10, "t1_ampeg_decay": 22, "t1_mix_pan": -30,
        "t2_osc_coarse": -20, "t2_ampeg_decay": 28, "t2_modeg_pitch": 40, "t2_mix_pan": 30,
        "cy_ampeg_decay": 85, "cy_mix_volume": 80, "cy_mix_pan": -20,
        "hh_ampeg_decay_closed": 5, "hh_ampeg_decay_open": 20, "hh_mod_vel_vol": 1, "hh_mix_volume": 90,
        "hh_mix_pan": 15,
    }))
    a = pat("BREAK A", length=32)
    a.row(BD, "X.........X..... ..X.......x.....")
    a.row(SD, "....X..g.g..X..g ....X..g.g..X.g.")
    a.row(HHC, "x.o.x.o.x.o.x.o. x.o.x.o.x.o.x...")
    a.row(HHO, ".............. . ..............o.")
    a.row(CY, "o............... ................")
    a.row(T1, "................ ...........g....")
    a.row(T2, "................ ............g...")
    b = pat("BREAK B", length=32)
    b.row(BD, "X.........X..... ..X...X.........")
    b.row(SD, "....X..g.g..X..g ....X..g..X.X.XX")
    b.row(HHC, "x.o.x.o.x.o.x.o. x.o.x.o.........")
    b.row(T1, "................ ........x..x....")
    b.row(T2, "................ .........x..x...")
    b.row(CY, "o............... ................")
    b.row(HHO, "..............o. ................")
    s.patterns += [a, b]
    s.song = [0, 0, 0, 1]
    out.append(s)

    # Electro: an 808-like kick (long, low, pitch EG), FM toms tuned by
    # step notes, a clap, the cymbal slot as an FM bell; B: a second kit
    # (a longer kick, the toms higher): a kit per pattern
    s = Style("electro", "Electro", 128, "808-like kick, FM toms played by step notes, clap, FM bell; "
              "B: its own kit (a kit per pattern)", level=0.45)
    electro = {
        "bd_osc_coarse": -33, "bd_ampeg_decay": 62, "bd_ampeg_slope": 60, "bd_modeg_pitch": 35, "bd_modeg_decay": 30,
        "bd_mix_drive": 70,
        "t1_osc_coarse": -15, "t1_fm_amount": 60, "t1_fm_freq": 7, "t1_ampeg_decay": 30, "t1_modeg_pitch": 25,
        "t1_mix_pan": -25, "t1_mix_volume": 95,
        "t2_osc_coarse": -22, "t2_fm_amount": 50, "t2_fm_freq": 12, "t2_ampeg_decay": 34, "t2_mix_pan": 25,
        "t2_mix_volume": 95,
        "sd_osc_coarse": 0, "sd_noise_mix": 115, "sd_noise_freq": 95, "sd_noise_repeat": 3, "sd_ampeg_decay": 20,
        "sd_filter_type": 2, "sd_filter_cutoff": 82, "sd_filter_resonance": 25,
        "cy_mix_volume": 45, "cy_ampeg_decay": 12, "cy_filter_cutoff": 85,
        "hh_ampeg_decay_closed": 6, "hh_ampeg_decay_open": 30, "hh_mix_volume": 85,
    }
    s.kits.append(Kit("ELECTRO", "all_drums", dict(electro, sd_mix_engine=1)))
    s.kits.append(Kit("ELECTR2", "all_drums", dict(electro, sd_mix_engine=1, bd_ampeg_decay=80, bd_osc_coarse=-35,
                                                    t1_osc_coarse=-8, t2_osc_coarse=-14, t1_fm_amount=80,
                                                    hh_filter_cutoff=105)))
    a = pat("ELECTRO A", kit=0)
    a.row(BD, "X..x..x...X..x..")
    a.row(SD, "....X.......X...")
    for i, n in ((10, 60), (14, 63)):
        a.hit(T1, i, 100, note=n)
    a.hit(T2, 6, 95, note=60).hit(T2, 15, 80, note=55)
    a.row(CY, "x.....x...x.....")
    a.row(HHC, "o.oo.oo.o.oo.o.o")
    a.row(HHO, ".......x........")
    b = pat("ELECTRO B", kit=1)
    b.row(BD, "X..x..x...X.x...")
    b.row(SD, "....X.......X..x")
    for i, n in ((2, 67), (3, 65), (10, 60), (11, 62), (14, 63)):
        b.hit(T1, i, 95, note=n)
    b.hit(T2, 6, 95, note=58).hit(T2, 7, 80, note=55)
    b.row(CY, "x.......x.......")
    b.row(HHC, "o.oo.o..o.oo.o..")
    b.row(HHO, "......x.......x.")
    s.patterns += [a, b]
    s.song = [0, 0, 0, 1]
    out.append(s)

    # Hip-Hop: swing by the pattern's shuffle, the snare laid back by a
    # shift of an eighth of a step (about 21 ms at 90 BPM); B: a variation with an open hat and a tom
    s = Style("hiphop", "Hip-Hop", 90, "boom bap: swing (shuffle), laid-back snare (shift); B: variation", level=0.7)
    s.kits.append(Kit("BOOMBAP", "init", {
        "bd_osc_coarse": -30, "bd_ampeg_decay": 32, "bd_modeg_pitch": 38, "bd_filter_cutoff": 100,
        "bd_trans_wave": 3, "bd_trans_volume": 50, "bd_mix_drive": 80,
        "sd_osc_coarse": -14, "sd_ampeg_decay": 20, "sd_noise_mix": 70, "sd_filter_cutoff": 105,
        "sd_mod_vel_vol": 1, "sd_mix_drive": 75,
        "t1_osc_coarse": -16, "t1_ampeg_decay": 24, "t1_mix_pan": -20, "t1_mix_volume": 90,
        "t2_osc_coarse": -26, "t2_ampeg_decay": 30, "t2_mix_volume": 90, "t2_mix_pan": 20,
        "cy_ampeg_decay": 75, "cy_mix_volume": 65, "cy_filter_cutoff": 80,
        "hh_ampeg_decay_closed": 5, "hh_ampeg_decay_open": 18, "hh_mod_vel_vol": 1, "hh_filter_cutoff": 95,
        "hh_mix_volume": 85, "master_sample_rate": 100,
    }))
    a = pat("HIPHOP A", shuffle=45)
    a.row(BD, "X.....x...X..x..")
    a.hit(SD, 4, 120, shift=1).hit(SD, 12, 120, shift=1).hit(SD, 15, 40)
    a.row(HHC, "x.o.x.o.x.o.x.oo")
    a.row(CY, "o...............")
    a.row(T2, "...........g....")
    a.row(T1, ".......g........")
    a.row(HHO, "..............o.")
    b = pat("HIPHOP B", shuffle=45)
    b.row(BD, "X.....x.X.x..x..")
    b.hit(SD, 4, 120, shift=1).hit(SD, 12, 120, shift=1).hit(SD, 7, 40).hit(SD, 9, 40)
    b.row(HHC, "x.o.x.o.x.o.x...")
    b.row(HHO, "..............x.")
    b.row(T1, "...........o....")
    b.row(T2, "...............o")
    b.row(CY, "o...............")
    s.patterns += [a, b]
    s.song = [0, 0, 0, 1]
    out.append(s)

    # Dub one-drop: the kick and a rim shot together on 3 only, off-beat
    # hats, the rim and a tom into a long, fed back delay (the FX bus)
    s = Style("dub", "Dub One Drop", 75, "one drop: kick and rim on 3, off-beat hats; rim and tom into "
              "a dotted eighth delay; B: variation", level=1.0)
    s.kits.append(Kit("DUB", "init", {
        "bd_osc_coarse": -32, "bd_ampeg_decay": 40, "bd_modeg_pitch": 30, "bd_filter_cutoff": 90,
        "sd_osc_coarse": 5, "sd_ampeg_decay": 5, "sd_noise_mix": 40, "sd_modeg_pitch": 20, "sd_mix_out": 6,
        "sd_mix_volume": 110, "sd_filter_type": 2, "sd_filter_cutoff": 95,
        "t1_osc_coarse": -12, "t1_ampeg_decay": 45, "t1_modeg_pitch": 60, "t1_modeg_decay": 60, "t1_mix_out": 6,
        "t1_mix_volume": 85,
        "t2_osc_coarse": -20, "t2_ampeg_decay": 26, "t2_mix_volume": 85, "t2_mix_pan": -25,
        "fx_type": 4, "fx_dry_wet": 40, "fx_p1": 102, "fx_p2": 127, "fx_p3": 55, "fx_p4": 92,
        "cy_osc_coarse": 60, "cy_ampeg_decay": 8, "cy_filter_cutoff": 100, "cy_mix_volume": 55, "cy_mix_pan": 30,
        "cy_mod_vel_vol": 1,
        "hh_ampeg_decay_closed": 6, "hh_ampeg_decay_open": 26, "hh_mix_volume": 85, "hh_mix_pan": -15,
        "hh_mod_vel_vol": 1,
    }))
    a = pat("DUB A")
    a.row(BD, "........X.......")
    a.row(SD, "........x.......")
    a.row(HHC, "..o...o...o...o.")
    a.row(CY, "g.-.g.-.g.-.g.-g")
    a.row(T2, "..............o.")
    a.hit(T1, 15, 90, prob=50, note=67)
    a.row(HHO, "......o.........")
    b = pat("DUB B")
    b.row(BD, "........X.......")
    b.row(SD, "........x.....x.")
    b.row(HHC, "..o...o...o.....")
    b.row(HHO, "..............o.")
    b.row(CY, "g.-.g.-.g.-.g.-.")
    b.hit(T1, 11, 90, note=60).hit(T1, 13, 85, note=63)
    b.row(T2, "...g............")
    s.patterns += [a, b]
    s.song = [0, 0, 0, 1]
    out.append(s)

    # Polyrhythm: tracks of different lengths running against each other
    # (16 against 5, 7, 12, 9, 3); B: other lengths (6, 10, 15, 7, 5)
    s = Style("polyrhythm", "Polyrhythm", 120, "track lengths 16 / 5 / 7 / 12 / 9 / 3 against each other; "
              "B: 16 / 6 / 10 / 15 / 7 / 5", level=0.52)
    s.kits.append(Kit("POLY", "all_drums", {
        "bd_osc_coarse": -30, "bd_ampeg_decay": 26,
        "t1_osc_coarse": -8, "t1_ampeg_decay": 16, "t1_mix_pan": -40,
        "t2_osc_coarse": 0, "t2_ampeg_decay": 12, "t2_mix_pan": 40,
        "sd_mix_pan": -15, "cy_mix_pan": 35, "cy_ampeg_decay": 18, "cy_mix_volume": 55, "cy_filter_cutoff": 85,
        "hh_mix_pan": -30,
        "hh_mod_vel_vol": 1,
    }))
    for name, lengths in (("POLY A", (16, 5, 7, 12, 9, 3, 16)), ("POLY B", (16, 6, 10, 15, 7, 5, 16))):
        p = pat(name)
        for t, n in enumerate(lengths):
            p.length(t, n)
        p.row(BD, "X...x...X...x...")
        p.hit(T1, 0, 110).hit(T1, 3, 80)
        p.hit(T2, 0, 105).hit(T2, 4, 80)
        p.hit(SD, 0, 100).hit(SD, lengths[SD] // 2, 70)
        p.hit(CY, 0, 90)
        for i in range(lengths[HHC]):
            p.hit(HHC, i, 100 if i == 0 else 55)
        p.hit(HHO, 14, 70)
        s.patterns.append(p)
    s.song = [0, 0, 1, 1]
    out.append(s)

    # Euclid: every track an Euclidean rhythm (hits spread evenly over its
    # length), lengths 16, 8, 12, 16, 13, 16; B: other spreads
    s = Style("euclid", "Euclid", 110, "Euclidean rhythms: E(4,16) E(3,8) E(5,12) E(2,16)+4 E(5,13) E(11,16) "
              "E(1,16); B: E(5,16) E(5,8) E(7,12) E(3,16)+4 E(4,9) E(9,16)", level=0.52)
    s.kits.append(Kit("EUCLID", "init", {
        "bd_osc_coarse": -30, "bd_ampeg_decay": 28,
        "t1_osc_coarse": -10, "t1_ampeg_decay": 14, "t1_mix_pan": -35,
        "t2_osc_coarse": -16, "t2_ampeg_decay": 20, "t2_mix_pan": 35,
        "sd_ampeg_decay": 14, "cy_osc_coarse": 55, "cy_ampeg_decay": 30, "cy_mix_volume": 75, "cy_mix_pan": 25,
        "hh_ampeg_decay_closed": 4, "hh_ampeg_decay_open": 20, "hh_mod_vel_vol": 1,
    }))
    for name, spec in (("EUCLID A", ((4, 16, 0), (3, 8, 0), (5, 12, 1), (2, 16, 4), (5, 13, 0), (11, 16, 0), (1, 16, 14))),
                       ("EUCLID B", ((5, 16, 0), (5, 8, 1), (7, 12, 0), (3, 16, 4), (4, 9, 2), (9, 16, 0), (2, 16, 6)))):
        p = pat(name)
        for t, (hits, steps, rot) in enumerate(spec):
            p.length(t, steps)
            for i, on in enumerate(euclid(hits, steps, rot)):
                if on:
                    p.hit(t, i, 110 if i == 0 and t == BD else 85)
        s.patterns.append(p)
    s.song = [0, 0, 1, 1]
    out.append(s)
    return out


# ---- writing ----

def write_project(m, style, kits, folder):
    """the style as an LXR project folder"""
    os.makedirs(folder, exist_ok=True)

    def put(name, data):
        with open(os.path.join(folder, name), "wb") as f:
            f.write(data)

    globals_ = bytearray(31)
    globals_[edsbundle.GLOBAL_BPM] = style.bpm
    globals_[edsbundle.GLOBAL_PATTERN_MODE] = 1     # kit autoload
    globals_[30] = 1                                 # the limiter (PAR_MIXER_LIMITER)
    put("GLO.CFG", bytes(globals_))
    put("PRJ.NFO", style.name.encode("latin1")[:8].ljust(8, b"\0"))
    for nr, kit in enumerate(style.kits):
        values = dict(kits[kit.base])
        values.update(kit.settings)
        for slot in m["slots"]:
            sym = "%s_mix_volume" % slot["prefix"]
            values[sym] = round(values[sym] * style.level)
        params, engines = kit_from_values(m, values)
        put("%02d-%s.SND" % (nr, kit.name[:5]), lxr.pack_kit(kit.name, params, engines))
    for nr, p in enumerate(style.patterns):
        put("%02d-%s.PAT" % (nr, re.sub(r"\W", "", p.name)[:5]), p.data())
    if style.song:
        put("00-SONG.SNG", lxr.pack_song(style.name[:8], style.song, lxr.SONG_LOOP))


def build(m, bundle_dir, snippet, presets_ttl, project_dir=None):
    """patterns.ttl and the manifest snippet; returns [(style, preset uri, chunk)]"""
    kits = factory_kits(presets_ttl)
    uri = m["uri"]
    bank = "%s#%s" % (uri, BANK_FRAGMENT)
    tmp = tempfile.mkdtemp(prefix="eds-factory-")
    order = edsbundle.project_order(m)
    presets = []
    body, manifest = [], []
    try:
        for style in styles(m):
            folder = os.path.join(project_dir or tmp, style.slug)
            if os.path.isdir(folder):
                shutil.rmtree(folder)
            write_project(m, style, kits, folder)

            def warn(text, style=style):
                raise ValueError("%s: %s" % (style.slug, text))

            pc = edsbundle.ProjectChunk(m, folder, warn)
            chunk = pc.chunk(0, 0, False)
            values = edsbundle.port_values(m, pc, 0, 0, False, warn)
            preset = "%s#pattern_%s" % (uri, style.slug)
            text = edsbundle.preset_ttl(m, preset, style.name, bank, values, order, chunk, "")
            # the subject and the bank as the plugin bundle's absolute URIs
            body.append(text.split(edsbundle.PREFIXES, 1)[1].replace("\n\ta pset:Preset ;",
                                                                    "\n\ta pset:Preset ;\n\trdfs:comment %s ;"
                                                                    % snd2lv2.ttl_string(style.comment), 1))
            manifest.append("<%s>\n\ta pset:Preset ;\n\tlv2:appliesTo <%s> ;\n\trdfs:label %s ;\n"
                            "\trdfs:seeAlso <patterns.ttl> .\n" % (preset, uri, snd2lv2.ttl_string(style.name)))
            presets.append((style, preset, chunk))
    finally:
        shutil.rmtree(tmp)
    head = ("# generated by tools/make_factory.py: do not edit\n# SPDX-License-Identifier: GPL-3.0-only\n" + edsbundle.PREFIXES)
    with open(os.path.join(bundle_dir, "patterns.ttl"), "w", encoding="utf-8") as f:
        f.write(head + "<%s>\n\ta pset:Bank ;\n\tlv2:appliesTo <%s> ;\n\trdfs:label %s .\n\n"
                % (bank, uri, snd2lv2.ttl_string(BANK_LABEL)) + "\n".join(body))
    with open(snippet, "w", encoding="utf-8") as f:
        f.write("# generated by tools/make_factory.py: the factory pattern presets' manifest entries\n"
                "# (tools/gen_ttl.c appends them to edrumsynth.lv2/manifest.ttl)\n\n"
                "<%s>\n\ta pset:Bank ;\n\tlv2:appliesTo <%s> ;\n\trdfs:label %s ;\n\trdfs:seeAlso <patterns.ttl> .\n\n"
                % (bank, uri, snd2lv2.ttl_string(BANK_LABEL)) + "\n".join(manifest))
    return presets


def main(argv=None):
    ap = argparse.ArgumentParser(description="eDrumSynth's factory pattern presets (patterns.ttl)")
    ap.add_argument("bundle", nargs="?", default=os.path.join(os.path.dirname(HERE), "edrumsynth.lv2"),
                    help="the plugin bundle's folder (presets.ttl read, patterns.ttl written)")
    ap.add_argument("snippet", nargs="?", default=os.path.join(HERE, "factory_patterns.manifest.ttl"),
                    help="the manifest entries written (appended to manifest.ttl by gen_ttl)")
    ap.add_argument("--ports", default=os.path.join(HERE, "edrumsynth_ports.json"), help="the port map")
    ap.add_argument("--presets", help="the factory kits (default: the source bundle's presets.ttl)")
    ap.add_argument("--project-dir", help="also keep the LXR project folders here")
    ap.add_argument("--snapshot", metavar="DIR", help="a Zynthian demo snapshot per style")
    ap.add_argument("--prog", type=int, default=0, help="the first snapshot's program number")
    args = ap.parse_args(argv)
    m = snd2lv2.load_ports(args.ports)
    os.makedirs(args.bundle, exist_ok=True)
    presets_ttl = args.presets or os.path.join(os.path.dirname(HERE), "edrumsynth.lv2", "presets.ttl")
    presets = build(m, args.bundle, args.snippet, presets_ttl, args.project_dir)
    for style, preset, chunk in presets:
        print("%-12s %3d bpm, %d patterns, %d kits, %d bytes of state" % (style.name, style.bpm, len(style.patterns),
                                                                          len(style.kits), len(chunk)))
    if args.snapshot:
        import lxr2preset
        os.makedirs(args.snapshot, exist_ok=True)
        for i, (style, preset, _) in enumerate(presets):
            path = os.path.join(args.snapshot, "%03d-%s.zss" % (args.prog + i, style.name))
            lxr2preset.write_snapshot(path, style.name, preset, "%s#%s" % (m["uri"], BANK_FRAGMENT), style.bpm)
            print(path)


if __name__ == "__main__":
    main()
