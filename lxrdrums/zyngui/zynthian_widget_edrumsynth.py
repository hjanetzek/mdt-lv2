# SPDX-License-Identifier: GPL-3.0-only
"""eDrumSynth as a uniwidgets declaration: a drum-machine view of mdt-lv2's eDrumSynth (the LXR
drum engine of Erica Synths' LXR firmware via OpenElixir-02 and MicroDexed-touch; GPL-3.0-only,
as the plugin), the same in zynthian's Tk and Qt UIs. The six voice slots (tap: select, the pad
below: audition its note), the selected voice's SOUND and MOD pages (the MOD sections follow the
slot's engine), FX / MASTER, the global MIDI mode (Kit / Multi) and LXR CC, and SEQ: the step sequencer (0.3.0's
panel ports): the 7 tracks x the 16 steps of the page, the playheads and trigger flashes, a tap
toggles a step (and selects it), a long press selects it only, the cells past each track's
length darker (0.3.1: the edited track's); the transport, the selected step's fields (read back from the plugin), the track
(track, length, Euclid, mutes) and the pattern (edit / play pattern, song, kit, copy / paste),
the values to fine-tune on steppers (- / + buttons, held: repeat). A section is an encoder group: a touched control selects it
and the four knobs drive it; arrows: up/down the voice, left/right the group (SEQ: left/right the
step, up/down the track; at the ends of the page left/right turn the page); Z the native
controller pages, which come in this widget's order, an encoder group a page (the plugin's
lv2:displayPriority is generated from what build() draws: mdt-lv2's lxrdrums/tools/page_order.py).

Shipped in eDrumSynth's own bundle (mdt-lv2: lxrdrums/zyngui/), declared in its manifest.ttl as a
zyngui:widget. The library: an installed uniwidgets whose API fits this declaration (our Qt UI,
Nura's package, a later zynthian), else the bundle's private copy of uniwidgets' Tk runtime,
loaded as the package "edrumsynth_uw" (never as "uniwidgets": zynthian runs every widget in one
process, so another widget's copy would win). If neither loads, the import fails and zynthian
shows the plugin's controller pages."""

import os
import sys

API = (0, 2)   # 0.2: the semantic colour roles (mute, play)

_PRIVATE = "edrumsynth_uw"      # the bundle's copy (tools/uw_private.cmake writes it)


def _api_fits(lib_api, need):
    """uniwidgets' rule (core/widget.py _api_ok): the same major version, at least the minor"""
    try:
        return lib_api[0] == need[0] and lib_api[1] >= need[1]
    except (TypeError, IndexError, KeyError):
        return False


def _private_uniwidgets(need):
    """The bundle's copy as the package _PRIVATE; the one already loaded when its PIN is the same"""
    import importlib.util
    pkg = os.path.join(os.path.dirname(os.path.abspath(__file__)), _PRIVATE)
    with open(os.path.join(pkg, "PIN"), encoding="utf-8") as f:
        pin = f.read().strip()
    mod = sys.modules.get(_PRIVATE)
    if mod is not None and getattr(mod, "__uw_pin__", None) == pin:
        return mod
    for name in [n for n in sys.modules if n == _PRIVATE or n.startswith(_PRIVATE + ".")]:
        del sys.modules[name]   # another version (an update of the bundle while the UI runs)
    spec = importlib.util.spec_from_file_location(_PRIVATE, os.path.join(pkg, "__init__.py"),
                                                  submodule_search_locations=[pkg])
    mod = importlib.util.module_from_spec(spec)
    mod.__uw_pin__ = pin
    sys.modules[_PRIVATE] = mod     # before running it: its own imports name it
    try:
        spec.loader.exec_module(mod)
        if not _api_fits(getattr(mod, "API", None), need):
            raise ImportError(f"API {getattr(mod, 'API', None)}, needs {need}")
    except BaseException:
        for name in [n for n in sys.modules if n == _PRIVATE or n.startswith(_PRIVATE + ".")]:
            del sys.modules[name]
        raise
    return mod


def _uniwidgets(need):
    """zw: an installed uniwidgets whose API fits, else the bundle's copy; ImportError if neither"""
    why = []
    try:
        import uniwidgets
        if _api_fits(getattr(uniwidgets, "API", None), need):
            return uniwidgets
        why.append(f"installed uniwidgets has API {getattr(uniwidgets, 'API', None)}")
    except Exception as e:      # not installed, or broken
        why.append(f"installed uniwidgets: {e!r}")
    try:
        return _private_uniwidgets(need)
    except Exception as e:
        why.append(f"bundled {_PRIVATE}: {e!r}")
    raise ImportError(f"eDrumSynth widget: no uniwidgets with API {need[0]}.{need[1]}+ ({'; '.join(why)})")


zw = _uniwidgets(API)

PLUGIN_URI = "https://github.com/hjanetzek/mdt-lv2/edrumsynth"
ENGINES = ["drum", "snare", "cymbal", "hihat"]

# (prefix, tab label, stock engine, audition pads: (label, General MIDI note))
SLOTS = [
    ("bd", "BD", 0, (("BD", 36),)),
    ("t1", "TOM 1", 0, (("T1", 48),)),
    ("t2", "TOM 2", 0, (("T2", 43),)),
    ("sd", "SNARE", 1, (("SD", 38),)),
    ("cy", "CYMBAL", 2, (("CY", 49),)),
    ("hh", "HI-HAT", 3, (("CH", 42), ("OH", 46))),
]

ALL = set(range(4))
DRUM, SNARE, CYM, HAT = 0, 1, 2, 3

# Per-voice sections: (title, [(suffix, short label, engines)]); "*" stands for the slot prefix.
# One section = one encoder group (at most four controls). This order (and seq_view's) is zynthian's
# page order: the plugin's priorities follow it (lxrdrums/tools/page_order.py, regenerate), every
# encoder group one controller page (tests/pages_test.py)
SOUND = [
    ("MIX", [("mix_engine", "ENGINE", ALL), ("mix_volume", "LEVEL", ALL), ("mix_pan", "PAN", ALL),
             ("mix_drive", "DRIVE", ALL)]),
    ("OSC", [("osc_coarse", "COARSE", ALL), ("osc_fine", "FINE", ALL), ("osc_wave", "WAVE", ALL),
             ("osc_pwm", "PW", ALL)]),
    ("AMP EG", [("ampeg_attack", "ATTACK", ALL), ("ampeg_decay", "DECAY", ALL),
                ("ampeg_decay_closed", "DEC CL", ALL), ("ampeg_decay_open", "DEC OP", ALL),
                ("ampeg_slope", "SLOPE", ALL)]),
    ("FILTER", [("filter_cutoff", "CUTOFF", ALL), ("filter_resonance", "RESO", ALL),
                ("filter_type", "TYPE", ALL), ("filter_drive", "DRIVE", ALL)]),
]
MOD = [
    ("TRANSIENT", [("trans_wave", "WAVE", ALL), ("trans_volume", "LEVEL", ALL), ("trans_freq", "FREQ", ALL)]),
    ("MOD EG", [("modeg_decay", "DECAY", {DRUM, SNARE}), ("modeg_slope", "SLOPE", {DRUM, SNARE}),
                ("modeg_pitch", "PITCH", {DRUM, SNARE})]),
    ("FM", [("fm_amount", "AMOUNT", {DRUM}), ("fm_freq", "FREQ", {DRUM}), ("fm_wave", "WAVE", {DRUM}),
            ("fm_mode", "MODE", {DRUM})]),
    ("NOISE", [("noise_freq", "FREQ", {SNARE}), ("noise_mix", "MIX", {SNARE}), ("noise_repeat", "REPEAT", {SNARE})]),
    ("MOD OSC", [("modosc_freq1", "FREQ 1", {CYM, HAT}), ("modosc_gain1", "GAIN 1", {CYM, HAT}),
                 ("modosc_freq2", "FREQ 2", {CYM, HAT}), ("modosc_gain2", "GAIN 2", {CYM, HAT})]),
    ("MOD WAVE", [("modosc_wave1", "WAVE 1", {CYM, HAT}), ("modosc_wave2", "WAVE 2", {CYM, HAT}),
                  ("modosc_repeat", "REPEAT", {CYM})]),
    ("LFO", [("lfo_freq", "RATE", ALL), ("lfo_amount", "AMOUNT", ALL), ("lfo_wave", "WAVE", ALL),
             ("lfo_sync", "SYNC", ALL)]),
]
GLOBAL = [
    ("FX", [("fx_type", "TYPE"), ("fx_dry_wet", "DRY/WET"), ("fx_p1", "P1"), ("fx_p2", "P2")]),
    ("FX 2", [("fx_p3", "P3"), ("fx_p4", "P4"), ("fx_dist_type", "DIST"), ("fx_delay_type", "DELAY")]),
    ("MASTER", [("master_dj_filter", "DJ FILT"), ("master_dj_reso", "DJ RESO"),
                ("master_sample_rate", "RATE"), ("master_limiter", "LIMIT")]),
]
PAGES = ["SOUND", "MOD", "FX", "SEQ"]
SEQ = 3

# The sequencer's tracks in the plugin's order: (label, symbol suffix)
TRACKS = [("BD", "bd"), ("T1", "t1"), ("T2", "t2"), ("SD", "sd"), ("CY", "cy"), ("CH", "hhc"), ("OH", "hho")]
SEQ_SUB = ["STEP", "TRACK", "PATTERN"]
# the selected step's inputs and the outputs that read them back
STEP_FIELDS = {"seq_step_velocity": "seq_out_step_velocity", "seq_step_note": "seq_out_step_note",
               "seq_step_prob": "seq_out_step_prob", "seq_step_flam": "seq_out_step_flam",
               "seq_step_shift": "seq_out_step_shift", "seq_lock1_target": "seq_out_lock1_target",
               "seq_lock1_value": "seq_out_lock1_value", "seq_lock2_target": "seq_out_lock2_target",
               "seq_lock2_value": "seq_out_lock2_value"}
# the edited track's and pattern's inputs (0.3.1: they edit the project) and their read backs
PATTERN_FIELDS = {"seq_track_length": "seq_out_track_length", "seq_shuffle": "seq_out_shuffle",
                  "seq_kit": "seq_out_kit"}
FIELDS = dict(STEP_FIELDS, **PATTERN_FIELDS)
READ_FIELD = {v: k for k, v in FIELDS.items()}
EDIT_HOLD = 0.6         # seconds a field the user changed isn't overwritten by its (lagging) read back
MIDI_MODE, LXR_CC = "master_midi_mode", "master_lxr_cc"


def clamp(v, lo, hi):
    return lo if v < lo else (hi if v > hi else v)


def sections(page, slot, engine, present=None):
    """[(title, [(symbol, label)])] of a page for a voice slot running engine; sections left
    empty for this engine are dropped, at most four controls each (present: the symbols the
    plugin has, None: all)"""
    out = []
    if page == 2:
        src = [(t, [(s, lb) for s, lb in items]) for t, items in GLOBAL]
    else:
        prefix = SLOTS[slot][0]
        src = [(t, [(f"{prefix}_{suf}", lb) for suf, lb, engs in items if engine in engs])
               for t, items in (SOUND if page == 0 else MOD)]
    for title, items in src:
        items = [(s, lb) for s, lb in items if present is None or s in present][:4]
        if items:
            out.append((title, items))
    return out


def pattern_text(v, z=None):
    v = int(round(v))
    return "PLAYING" if v >= 64 else f"{v + 1:02d}"


def kit_text(v, z=None):
    v = int(round(v))
    return "NONE" if v >= 64 else f"{v + 1:02d}"


def one_based(v, z=None):
    return str(int(round(v)) + 1)


def track_text(v, z=None):
    t = int(round(v))
    return TRACKS[t][0] if 0 <= t < len(TRACKS) else str(t)


def page_cell(selected, page):
    """seq_out_selected (0..63) -> its column on the page (None: on another page)"""
    c = int(round(selected)) - 16 * int(round(page))
    return c if 0 <= c < 16 else None


def engine_of(value):
    try:
        return int(clamp(round(float(value)), 0, 3))
    except (TypeError, ValueError):
        return 0


def audition_chan(midi_mode, chain_chan):
    """The MIDI channel (0-based) of an audition note: Multi mode plays the drum map on
    channel 10; Kit mode takes any channel (the chain's, channel 10 for 'all channels')"""
    if midi_mode >= 0.5 or chain_chan is None or not 0 <= int(chain_chan) < 16:
        return 9
    return int(chain_chan)


class EDrumSynth(zw.Widget):
    title = "eDrumSynth"
    voice = zw.state(0, count=len(SLOTS))
    tab = zw.state(0)
    seq_sub = zw.state(0, count=len(SEQ_SUB))
    nav = zw.Nav(updown="voice", leftright="group", keep_group=("voice",))
    monitor_hz = 20         # the playheads and trigger flashes (80 ms long)
    # not on the widget's pages (the native pages have them)
    left_out = ("*_lfo_dest_*", "*_lfo_offset", "*_lfo_retrigger", "*_mix_out", "*_mix_sample_rate", "*_mod_vel_*",
                "fx_comp_ratio", "fx_out", "fx_ring_wave",
                "seq_step", "seq_button*")      # (SEQ: the grid's selection and taps)

    def __init__(self):
        self._edited = {}       # input -> (time, selection key) of the user's last change
        self._synced = {}       # input -> the value the read back wrote (not a user change)

    def note_chan(self):
        return audition_chan(self.value(MIDI_MODE), getattr(self.processor, "midi_chan", None))

    @zw.on_state("voice")
    def voice_picked(self, name, value):
        if self.tab == 2:
            self.tab = 0

    def header(self):
        return zw.Row(zw.Label(["e", ("DRUM", "select"), "SYNTH"], weight=15), zw.NativeButton("Z", weight=4),
                      zw.LearnButton(weight=7), zw.OptionsButton(weight=5),
                      zw.Spacer(weight=3), zw.TabBar(PAGES, bind="tab", weight=42),
                      zw.Selector(MIDI_MODE, options=["KIT", "MULTI"], label="", cols=2, accent="bar", weight=14),
                      zw.Toggle(LXR_CC, label="LXR CC", accent="bar", weight=10), weight=1)

    def voice_cell(self, i, engines):
        prefix, label, stock, pads = SLOTS[i]
        eng = engines[i]
        text = label + ("\n" + ENGINES[eng].upper() if eng != stock else "")
        return zw.Column(
            zw.Button(text, on=lambda i=i: self.voice == i and self.tab != 2, accent="select",
                      on_tap=zw.select(self, voice=i), weight=55),
            zw.Pads(*(zw.Pad(lb, note=n) for lb, n in pads), weight=45), gap=4)

    # SEQ: the grid

    def selected_cell(self):
        """(track, column) of the step the step fields edit, as the plugin reports it"""
        sel = self.monitor("seq_out_selected", -1)
        c = page_cell(sel, self.value("seq_page")) if sel >= 0 else int(self.value("seq_step"))
        return None if c is None else (self.value("seq_track"), c)

    def tap_step(self, row, col):
        """A tap: select the track and step, and press the step button (toggles it, selects it)"""
        self.set("seq_track", row)
        self.set("seq_step", col)
        self.pulse(f"seq_button{col + 1}")

    def pick_step(self, row, col):
        """A long press: select only"""
        self.set("seq_track", row)
        self.set("seq_step", col)

    def _sel_key(self):
        return (self.monitor("seq_out_selected", -1), self.value("seq_track"), self.monitor("seq_out_edit_pattern", -1))

    def track_length(self, row):
        """The grid's row length: the track's own (0.3.2: seq_out_len_<track>, in the edited
        pattern); 0.3.1 has only the edited track's (seq_out_track_length), the other rows None
        (all steps shown inside)"""
        n = self.monitor(f"seq_out_len_{TRACKS[row][1]}", -1)
        if n >= 1:
            return n
        if row != int(self.value("seq_track")):
            return None
        return self.monitor("seq_out_track_length", -1)

    @zw.on_change(*FIELDS)
    def field_changed(self, sym, value):
        if self._synced.pop(sym, None) == value:
            return          # (the read back's own write)
        self._edited[sym] = (self.now(), self._sel_key())

    @zw.on_monitor(*READ_FIELD)
    def field_read(self, mon, value):
        """The plugin's value of the selected step's field (or the edited track's length, the
        pattern's shuffle and kit) -> the input (so the knob starts there and an edit of another
        track or pattern changes it):
        not while the user's own change of it is on its way (same selection, EDIT_HOLD)"""
        sym = READ_FIELD[mon]
        z = self.zctrl(sym)
        if z is None or z.value == value:
            return
        t, key = self._edited.get(sym, (None, None))
        if t is not None and self.now() - t < EDIT_HOLD and key == self._sel_key():
            return
        self._synced[sym] = value
        z.set_value(value)

    def _arrow(self, d_step=0, d_track=0):
        if self.tab != SEQ:
            return False
        if d_track:
            self.set("seq_track", (int(self.value("seq_track")) + d_track) % len(TRACKS))
        if d_step:
            step, page = int(self.value("seq_step")) + d_step, int(self.value("seq_page"))
            if not 0 <= step < 16:
                self.set("seq_page", (page + (1 if step > 15 else -1)) % 4)
                step %= 16
            self.set("seq_step", step)
        return True

    def cuia_arrow_left(self, params=None):
        return self._arrow(d_step=-1)

    def cuia_arrow_right(self, params=None):
        return self._arrow(d_step=1)

    def cuia_arrow_up(self, params=None):
        return self._arrow(d_track=-1)

    def cuia_arrow_down(self, params=None):
        return self._arrow(d_track=1)

    def draw_status(self, g, node):
        """The transport's state: running, the pattern playing (and the next one), song position,
        the edited pattern, the tempo, the shuffle"""
        run = self.monitor("seq_out_running") >= 0.5
        play, nxt = int(self.monitor("seq_out_playing")), int(self.monitor("seq_out_next"))
        w, h = g.w, g.h
        g.rect(0, 0, w, h, role="panel", radius=3)
        g.rect(4, h * 0.2, h * 0.6, h * 0.6, role="play" if run else "track", radius=2)
        pat = f"{play + 1:02d}" + (f">{nxt + 1:02d}" if nxt != play else "")
        song = f" S{int(self.monitor('seq_out_song_pos')) + 1}" if self.value("seq_song_mode") >= 0.5 else ""
        cols = [("PAT", pat + song), ("EDIT", f"{int(self.monitor('seq_out_edit_pattern')) + 1:02d}"),
                ("BPM", f"{self.monitor('seq_out_bpm'):.0f}"), ("SHUF", f"{int(self.monitor('seq_out_shuffle'))}")]
        x0 = h * 0.6 + 10
        cw = (w - x0) / len(cols)
        for i, (k, v) in enumerate(cols):
            x = x0 + i * cw + cw / 2
            g.text(x, h * 0.27, k, role="label", size=0.9 * h / 40)
            g.text(x, h * 0.68, v, role="value", size=1.15 * h / 40, font="font", bold=True)

    def seq_view(self):
        trans = zw.Row(
            zw.Selector("seq_mode", options=["OFF", "HOST", "INT"], label="", cols=3, accent="bar", weight=21),
            zw.Toggle("seq_play", label="PLAY", accent="play", weight=10),
            zw.Canvas(self.draw_status, fps=10, weight=43),
            zw.Selector("seq_page", options=["1-16", "17-32", "33-48", "49-64"], label="", cols=4, weight=26),
            weight=1.15)
        grid = zw.Steps([zw.StepRow(lb, mask=f"seq_out_grid_{s}", pos=f"seq_out_pos_{s}",
                                    length=lambda r=r: self.track_length(r)) for r, (lb, s) in enumerate(TRACKS)],
                        flash="seq_out_flash", dimmed="seq_out_mutes", selected=self.selected_cell,
                        offset=lambda: 16 * self.value("seq_page"),
                        intensity=[f"seq_out_vel{i}" for i in range(1, 17)],
                        intensity_row=lambda: self.value("seq_track"),
                        on_tap=self.tap_step, on_long=self.pick_step, long_ms=450, weight=4.3)
        f, st = zw.auto, zw.Stepper
        if self.seq_sub == 0:
            body = [zw.Section("STEP", f("seq_step_velocity", label="VEL"), f("seq_step_note", label="NOTE"),
                               f("seq_step_prob", label="PROB"), f("seq_step_flam", label="FLAM"),
                               f("seq_step_shift", label="SHIFT"), weight=5),
                    zw.Section("LOCKS", zw.Row(zw.Column(st("seq_lock1_target", label="L1 PARAM"),
                                                         st("seq_lock2_target", label="L2 PARAM"), weight=2.2),
                                               f("seq_lock1_value", label="L1 VAL"), f("seq_lock2_value", label="L2 VAL"),
                                               gap=2), weight=4)]
        elif self.seq_sub == 1:
            body = [zw.Section("TRACK", zw.Row(st("seq_track", label="TRACK", fmt=track_text, wrap=True),
                                               st("seq_track_length", label="LENGTH"),
                                               zw.Button("CLEAR", on_tap=zw.pulse("seq_clear_track"), weight=0.7)),
                               zw.Row(st("seq_euclid_fill", label="FILL"), st("seq_euclid_rotation", label="ROTATE"),
                                      zw.Button("EUCLID", on_tap=zw.pulse("seq_euclid"), weight=0.7)), weight=5),
                    zw.Section("MUTES", *(zw.Toggle(f"seq_mute_{s}", label=lb, accent="mute")
                                          for lb, s in TRACKS), cols=4, weight=3.4)]
        else:
            body = [zw.Section("PATTERN", zw.Row(st("seq_edit_pattern", label="EDIT", fmt=pattern_text),
                                                 st("seq_pattern", label="PLAY", fmt=one_based)),
                               zw.Row(zw.Button("COPY", on_tap=zw.pulse("seq_copy_pattern")),
                                      zw.Button("PASTE", on_tap=zw.pulse("seq_paste_pattern")),
                                      zw.Button("CLEAR", on_tap=zw.pulse("seq_clear_pattern"))), weight=4),
                    zw.Section("KIT / SONG", zw.Row(st("seq_kit", label="KIT", fmt=kit_text),
                                                    st("seq_song", label="SONG", fmt=one_based)),
                               zw.Row(zw.Toggle("seq_kit_autoload", label="AUTO KIT"),
                                      zw.Toggle("seq_song_mode", label="SONG MODE"),
                                      zw.Button("STORE KIT", on_tap=zw.pulse("seq_store_kit"))), weight=4),
                    zw.Section("GROOVE", f("seq_shuffle", label="SHUFFLE"), f("seq_tempo", label="TEMPO"), weight=2)]
        return [trans, zw.Row(grid, weight=4.3),
                zw.TabBar(SEQ_SUB, bind="seq_sub", weight=0.75),
                zw.Row(*body, gap=2, weight=4.1)]

    def build(self):
        if self.tab == SEQ:
            return zw.Column(self.header(), *self.seq_view())
        engines = [engine_of(self.value(p + "_mix_engine", e)) for p, _, e, _ in SLOTS]
        present = {s for s in self.processor.controllers_dict} if self.processor is not None else None
        # (MIX: wider for the ENGINE column beside its faders)
        page = [zw.Section(title, *(zw.auto(sym, label=lb) for sym, lb in items),
                           weight=1.2 if title == "MIX" else 1)
                for title, items in sections(self.tab, self.voice, engines[self.voice], present)]
        return zw.Column(
            self.header(),
            zw.Row(*(self.voice_cell(i, engines) for i in range(len(SLOTS))), weight=2.4),
            zw.Row(*page, gap=2, weight=8.3))


zynthian_widget_edrumsynth = zw.export(EDrumSynth)
