# SPDX-License-Identifier: GPL-3.0-or-later
"""zw.ModelWidget: a base for widgets of plugins with selectable models whose macros mean something
else per model (AMYX's macro_osc and modal_res). The models come from models.json in the
plugin's bundle (zw.plugin_file): models with their bank, name, short name, description and per
macro {"short", "text"} (older files: a plain string), and the banks ({"id", "name", "first",
"count"}). Without it: the model enum's labels, the generic macro names, fallback_banks.

The base gives the catalogue lookups, the bank state that follows the model, the model buttons
(model_browser), the relabelled macro faders (macro_faders), the model stepper (model_stepper) and
an info panel for a Canvas (draw_info: name, ACTIVE / SWITCHING... from the active-model monitor,
description, the macros' meanings, info_lines() of the subclass)."""

import json
import os

from uniwidgets.core import nodes as N
from uniwidgets.core.binding import percent
from uniwidgets.core.bundle import plugin_file
from uniwidgets.core.widget import Widget, on_change, state

_cache = {}


def parse_models(data, port="model"):
    """({value: model dict}, [(BANK NAME, range)]) from models.json data ([] banks if it has none)"""
    models, banks = {}, []
    if data.get("port", port) == port and isinstance(data.get("models"), list):
        models = {int(m["value"]): m for m in data["models"] if "value" in m}
    for b in data.get("banks") or ():
        try:
            banks.append((str(b.get("name") or b["id"]).upper(),
                          range(int(b["first"]), int(b["first"]) + int(b["count"]))))
        except (KeyError, TypeError, ValueError, AttributeError):
            pass
    return models, banks


def load_models(uri, bundle=None, port="model", path=None):
    """parse_models() of a models.json (path, else the bundle's found by zw.plugin_file), or
    ({}, []). Cached per file (path, mtime, port), so instances that resolve different files
    (a host plugin and a board) keep their own catalogues; not found is not cached (zynthian's lilv
    world may come later)"""
    path = path or plugin_file(uri, "models.json", bundle=bundle)
    try:
        key = (path, os.stat(path).st_mtime_ns, port)
    except (TypeError, OSError):
        return ({}, [])
    if key in _cache:
        return _cache[key]
    res = ({}, [])
    try:
        with open(path, encoding="utf-8") as f:
            res = parse_models(json.load(f), port)
    except (TypeError, OSError, ValueError, KeyError, AttributeError):
        pass
    if res[0]:
        _cache[key] = res
    return res


def short_label(text, n=16):
    """A fader label from a macro's meaning: up to n characters at word boundaries, no trailing
    filler words or parentheses ("Filter resonance and character" -> "FILTER RESONANCE")"""
    out = []
    for w in text.split("(")[0].split():
        if len(" ".join(out + [w])) > n:
            break
        out.append(w)
    while len(out) > 1 and out[-1].lower() in ("and", "the", "of", "vs", "between", "or"):
        out.pop()
    return (" ".join(out) or text[:n]).upper()


def wrap_text(text, width):
    """Lines of up to width characters at word boundaries"""
    lines, line = [], ""
    for w in text.split():
        if line and len(line) + 1 + len(w) > width:
            lines.append(line)
            line = w
        else:
            line = f"{line} {w}" if line else w
    return lines + [line] if line else lines


class ModelWidget(Widget):
    """Set plugin_uri, bundle (the bundle's directory name on the LV2 path), macros (symbols),
    generic ({sym: name} without models.json), fallback_banks ([(NAME, range)]), default_model;
    model_sym / active_sym name the model port and its active-model monitor."""

    plugin_uri = None
    bundle = None
    macros = ()
    generic = {}
    fallback_banks = []
    default_model = 0
    model_sym = "model"
    active_sym = "mon_model_active"
    info_inline = False     # the info panel: each macro's meaning on one line after its name
    bank = state(0)

    def catalog(self):
        models, banks = load_models(self.plugin_uri_of(), self.bundle, self.model_sym,
                                    path=self.plugin_file("models.json", self.bundle))
        return models, banks or self.fallback_banks or [("MODELS", range(len(self.models_from_enum())))]

    def banks(self):
        return self.catalog()[1]

    def models_from_enum(self):
        z = self.zctrl(self.model_sym)
        labels = list(getattr(z, "labels", None) or [])
        return {i: {"value": i, "name": s, "short": s, "desc": "", "params": {}} for i, s in enumerate(labels)}

    def models(self):
        """{value: model}: from the bundle, else the enum's labels"""
        return self.catalog()[0] or self.models_from_enum()

    def model(self, v):
        m = self.models().get(int(v))
        return m or {"value": int(v), "name": f"Model {int(v) + 1}", "short": str(int(v) + 1), "desc": "", "params": {}}

    def current(self):
        return int(round(self.value(self.model_sym, self.default_model)))

    def macro(self, m, sym):
        """The macro's meaning in model m ({"short", "text"} or, in older files, a string)"""
        p = m.get("params", {}).get(sym)
        return (p.get("text") or p.get("short")) if isinstance(p, dict) else p or self.generic.get(sym, sym)

    def macro_short(self, m, sym):
        p = m.get("params", {}).get(sym)
        if isinstance(p, dict) and p.get("short"):
            return str(p["short"]).upper()
        return short_label(self.macro(m, sym))

    def bank_of(self, v, default=0):
        return next((i for i, (_, r) in enumerate(self.banks()) if int(round(v)) in r), default)

    def resolve(self, processor):
        zctrls = super().resolve(processor)
        z = zctrls.get(self.model_sym)
        if z is not None:       # open on the bank of the model in use (quietly: before the first build)
            self.__dict__.setdefault("_zw_state", {})["bank"] = self.bank_of(getattr(z, "value", self.default_model))
        return zctrls

    @on_change("model")
    def _zw_follow_model(self, sym, value):
        b = self.bank_of(value, self.bank)
        if b != self.bank:
            self.bank = b

    def choose(self, v):
        return lambda: self.set(self.model_sym, v)

    # nodes

    def model_buttons(self, rng):
        return [N.Button(self.model(v).get("short") or str(v), on=lambda v=v: self.current() == v,
                         accent="active", on_tap=self.choose(v)) for v in rng]

    def model_browser(self, cols=4, tabs=True, weight=1):
        """The models as buttons: tabs=True: the banks as tabs above the current bank's grid;
        tabs=False: every bank, its name as a label above its grid"""
        banks = self.banks()
        if tabs:
            _, rng = banks[min(self.bank, len(banks) - 1)]
            return N.Column(N.TabBar([b for b, _ in banks], bind="bank", weight=1),
                            N.Grid(*self.model_buttons(rng), cols=cols, weight=2.4), weight=weight)
        rows = []
        for name, rng in banks:
            n = max(1, -(-len(rng) // cols))
            rows += [N.Label(name, role="text_off", size=0.45, weight=0.45),
                     N.Grid(*self.model_buttons(rng), cols=cols, weight=n)]
        return N.Column(*rows, gap=2, weight=weight)

    def macro_faders(self, fmt=percent):
        m = self.model(self.current())
        return [N.Fader(s, label=self.macro_short(m, s), fmt=fmt) for s in self.macros]

    def model_stepper(self, label="MODEL"):
        return N.Stepper(self.model_sym, label=label, fmt=lambda v, z: self.model(v)["short"], wrap=True,
                         orientation="vertical")

    # the info panel (Canvas(self.draw_info))

    def info_lines(self, m):
        """Extra (text, role) lines below the macros"""
        return []

    def draw_info(self, g, node):
        _, _, w, h = node.rect
        cur = self.current()
        act = int(round(self.monitor(self.active_sym, cur)))
        m = self.model(cur)
        g.rect(0, 0, w, h, role="panel", outline="panel_line")
        px = 12 * g.scale
        x, y = 6 * g.scale, 5 * g.scale
        bottom = h - px * 0.9

        def cols(size):         # characters per line (Audiowide: ~0.62 em wide)
            return max(8, int((w - 2 * x) / (px * size * 0.62)))

        g.text(x, y, m["name"], role="select", size=1.1, anchor="nw", bold=True)
        y += px * 1.5
        if act == cur:
            g.text(x, y, "ACTIVE", role="active", size=0.8, anchor="nw", bold=True)
        else:
            g.text(x, y, "SWITCHING... (playing %s)" % self.model(act)["short"], role="warning", size=0.8,
                   anchor="nw", bold=True)
        y += px * 1.3
        for line in wrap_text(m.get("desc", ""), cols(0.9))[:3]:
            g.text(x, y, line, role="text", size=0.9, anchor="nw")
            y += px * 1.1
        y += px * 0.4
        tab = px * 0.7 * 0.75 * (max((len(s) for s in self.macros), default=0) + 1.5)
        for s in self.macros:
            if y > bottom:
                break
            if self.info_inline:
                g.text(x, y + px * 0.1, s.upper(), role="text_off", size=0.7, anchor="nw", bold=True)
                text = self.macro(m, s)
                if text.lower().startswith(s.lower() + ":"):       # "Structure: stiffness" after STRUCTURE
                    text = text[len(s) + 1:].strip()
                for line in (wrap_text(text, int(cols(0.85) - tab / (px * 0.85 * 0.62))) or [""])[:2]:
                    g.text(x + tab, y, line, role="text", size=0.85, anchor="nw")
                    y += px * 1.0
                y += px * 0.15
                continue
            g.text(x, y, s.upper(), role="text_off", size=0.7, anchor="nw", bold=True)
            y += px * 0.85
            for line in wrap_text(self.macro(m, s), cols(0.85))[:2]:
                g.text(x + px * 0.6, y, line, role="text", size=0.85, anchor="nw")
                y += px * 1.0
            y += px * 0.2
        for text, role in self.info_lines(m):
            for line in wrap_text(text, cols(0.8)):
                if y > bottom:
                    return
                g.text(x, y, line, role=role, size=0.8, anchor="nw", bold=True)
                y += px * 1.0
