# SPDX-License-Identifier: GPL-3.0-or-later
"""The runtime of one declaration instance (one per processor), without UI imports: binding by
symbol, the tree (rebuilt when what build() read changes), encoder groups and the knobs,
navigation, following the native page, value states per node, monitors, the drawing callbacks,
and the semantic gestures (tap, double tap, long press, value changes) both backends feed.

A backend gives it a Host (the control screen, collapse, notes, the clock) and listens:
  host.rebuilt(rt)       the tree and layout are new (rt.nodes, node.rect, rt.states)
  host.changed(rt, ids)  these nodes' states changed (rt.states[id])
  host.drawn(rt, ids)    these canvas / plot nodes have a new display list (rt.drawings[id])
  host.imaged(rt, ids)   these image nodes have a new frame (rt.images[id] = (data, w, h, seq))"""

import logging
import time

from uniwidgets.core import binding as B
from uniwidgets.core import layout as L
from uniwidgets.core import marks as M
from uniwidgets.core import nodes as N
from uniwidgets.core import theme as T
from uniwidgets.core.draw import Graphics
from uniwidgets.core.widget import Pulse, check_api, reset as RESET

DOUBLE_SEC = 0.35
ANY = object()             # release(nid): any sub (the node's newest press)
PULSE_SEC = 0.06        # a trigger port's 1 (and 0) holds at least this long: the plugin sees each in a run()


class Stats:
    """Calls and seconds per kind (build, update, draw), as the shim's"""

    def __init__(self):
        self.reset()

    def reset(self):
        self.data = {}
        self.t0 = time.monotonic()

    def add(self, kind, seconds):
        n, s, mx = self.data.get(kind, (0, 0.0, 0.0))
        self.data[kind] = (n + 1, s + seconds, max(mx, seconds))

    def summary(self):
        el = max(1e-6, time.monotonic() - self.t0)
        return {k: {"n": n, "ms": round(s / n * 1000, 3), "max_ms": round(mx * 1000, 3), "load": round(s / el, 4)}
                for k, (n, s, mx) in self.data.items()}


class Host:
    """What a backend gives the runtime (override what differs)"""

    control = None          # zynthian's control screen (Tk zynthian_gui_control, or the shim's adapter)

    def collapse(self):
        pass

    def now(self):
        return time.monotonic()

    def send_note(self, chan, note, vel):
        try:
            from zyncoder.zyncore import lib_zyncore
            lib_zyncore.ui_send_note_on(chan & 0x0F, note & 0x7F, vel & 0x7F)
        except Exception as e:
            logging.debug(f"uniwidgets: no note: {e}")

    def binding(self, zctrl):
        """The controller's MIDI binding as short text ("" if none or unknown)"""
        try:
            from zyngui.zynthian_midi_learn_data import binding
            cm = self.control.zyngui.chain_manager
            b = binding(cm, zctrl)
            return b[0] if b else ""
        except Exception:
            return ""

    def rebuilt(self, rt):
        pass

    def changed(self, rt, ids):
        pass

    def drawn(self, rt, ids):
        pass

    def imaged(self, rt, ids):
        pass


_MISSING = object()


class Instance:

    def __init__(self, cls, host, host_tools=True):
        check_api(cls)
        self.cls = cls
        self.host = host
        self.host_tools = host_tools  # False: no Z / LEARN / OPT (nodes.drop_host_tools)
        self.w = cls()
        self.w._rt = self
        self.events = {"set": {}, "change": {}, "state": {}, "monitor": {}}
        for name in dir(cls):
            f = getattr(cls, name, None)
            for kind, syms in getattr(f, "_zw_events", ()):
                for s in syms:
                    self.events[kind].setdefault(s, []).append(getattr(self.w, name))
        self.processor = None
        self.zctrls = {}
        self.size = L.REF
        self.scale = 1.0
        self.min_text_px = 6        # drawings' smallest text (Qt: the theme's minLabelPx)
        self.root = None
        self.nodes = []
        self.states = {}
        self.drawings = {}
        self.groups = []            # [[sym, ...]] in page order
        self.group = 0
        self.by_sym = {}            # sym -> [node ids]
        self.last = {}              # sym -> last seen value (bound, build deps, on_change)
        self.build_deps = {}
        self._rec = None
        self._need_build = True
        self._changed_state = set()
        self.monitors = {}
        self._monitor_t = 0.0
        self.uses_monitors = False
        self._draw = {}             # node id -> {"deps": {...}, "mons": {...}, "t": time, "force": bool}
        self.presses = {}           # (node id, sub) -> [node id, sub, t, consumed, seq]: one per
                                    # finger (multitouch, Qt), the newest last
        self._seq = 0               # press counter: the newest press is the one the group follows
        self._last_tap = (None, 0.0)
        self._suppress = set()      # nodes whose drag is ignored until release (after a double tap)
        self._repeat = {}           # press key -> the time a held Stepper button steps again
        self.notes = {}
        self.shown = False
        self._bound = None
        self._screen_key = _MISSING
        self.stats = Stats()
        self.error = ""
        self.tool = ""              # "learn" / "options": taps learn / open options, values don't change
        self._learn = None          # (mode, zctrl) last seen while in learn mode
        self._pulses = {}           # sym -> [(due time, value)]: a trigger's pending writes (pulse)
        self._mon_last = {}         # sym -> the value on_monitor handlers last saw
        self._ports = None          # the processor's port info (scale points), read once (marks)
        self.images = {}            # image node id -> (data, w, h, seq): its newest frame
        self._image_t = {}          # image node id -> when its source is polled next
        self.latched = {}           # momentary node id -> the time it latched (held without a finger)
        self.latch_armed = False    # the next press on a latchable momentary latches it (self.latch_arm())
        self._mom_t = {}            # momentary node id -> when its newest press began
        self._mom_zero = {}         # momentary node id -> when its 0 is written (a release, after min_hold_ms)
        self._turns = {}            # encoder node id -> detents the widget gave it (its pointer without turns=)

    # Processor, size, visibility

    def set_processor(self, processor):
        if processor is not self.processor:
            self.processor = processor
            self.w.__dict__["_zw_state"] = {}
            self.group = 0
            self._screen_key = _MISSING
            self.tool, self._learn = "", None
        try:
            self.zctrls = self.w.resolve(processor) or {}
        except Exception as e:
            logging.exception(f"uniwidgets {self.cls.__name__}: resolve: {e}")
            self.zctrls = {}
        self._id_sym = {id(z): s for s, z in self.zctrls.items()}
        self._ports = None
        self.monitors = {}
        self._monitor_t = 0.0
        self._pulses = {}
        self._mon_last = {}
        self.images, self._image_t, self.latched, self._mom_t, self._mom_zero = {}, {}, {}, {}, {}
        self.latch_armed = False
        self.rebuild()

    def resize(self, w, h):
        w, h = max(1.0, float(w)), max(1.0, float(h))
        if (w, h) != self.size:
            self.size = (w, h)
            if self.root is not None:
                self._layout()
                for nid in self._draw:
                    self._draw[nid]["force"] = True
                for n in self.nodes:        # states in node pixels (plot handles) follow the size
                    if n.kind == "plot" and n.id in self.states:
                        self.states[n.id] = self._tool_state(n, self._state(n))
                self.host.rebuilt(self)
                self._redraw(force=True)

    def set_min_text(self, px):
        """The theme's smallest text for drawings (Graphics.text); redraws when it changes"""
        px = max(1, int(round(px)))
        if px != self.min_text_px:
            self.min_text_px = px
            for nid in self._draw:
                self._draw[nid]["force"] = True
            self._redraw(force=True)

    def show(self):
        self.shown = True
        self._bound = None
        self.bind_knobs()

    def hide(self):
        self.shown = False
        self.release_all()

    # Reads (recorded while build() or a draw callback runs)

    def zctrl(self, sym):
        return self.zctrls.get(sym)

    def read(self, sym, default=0.0):
        z = self.zctrls.get(sym)
        v = B.value(z, default) if z is not None else default
        if self._rec is not None:
            self._rec["v"][sym] = v
        return v

    def read_monitor(self, sym, default=0.0):
        self.uses_monitors = True
        try:
            v = float(self.monitors.get(sym, default))
        except (TypeError, ValueError):
            v = default
        if self._rec is not None:
            self._rec["m"][sym] = v
        return v

    def write(self, sym, value):
        return B.write(self.zctrls.get(sym), value)

    def note(self, note, vel=100):
        try:
            ch = self.w.note_chan()
        except Exception:
            ch = 0
        self.host.send_note(ch, note, vel)

    # The tree

    def state_changed(self, name, value):
        self._changed_state.add(name)
        self._need_build = True
        for f in self.events["state"].get(name, ()):
            self._call(f, name, value)

    def _build_tree(self):
        self._rec = {"v": {}, "m": {}}
        try:
            root = self.w.build()
        finally:
            rec, self._rec = self._rec, None
        if isinstance(root, (list, tuple)):
            root = N.Column(*root)
        if not isinstance(root, N.Node):
            raise TypeError(f"{self.cls.__name__}.build() returned {type(root).__name__}, not a zw node")
        root = self._resolve(root)
        return (root if self.host_tools else N.drop_host_tools(root)), rec

    def _resolve(self, node):
        """zw.auto -> the component for the controller's kind"""
        if node.kind == "auto":
            sym = node.props["sym"]
            z = self.zctrls.get(sym)
            kw = dict(node.props)
            kw.pop("sym")
            k = B.kind(z) if z is not None else "fader"
            gk = node.group_key
            if k == "toggle":
                n = N.Toggle(sym, group=gk, **kw)
            elif k == "selector":
                n = N.Selector(sym, group=gk, **kw)
            elif k == "step":
                n = N.Fader(sym, steps=B.choice_values(z), group=gk, **kw)
            else:
                n = N.Fader(sym, group=gk, **kw)
            n.weight, n.min, n.key = node.weight, node.min, node.key
            n.on_tap, n.on_long, n.on_double = node.on_tap, node.on_long, node.on_double
            return n
        node.children = [self._resolve(c) for c in node.children]
        return node

    def rebuild(self):
        if self.processor is None:
            return
        t0 = time.perf_counter()
        old_groups = self.groups
        try:
            root, rec = self._build_tree()
        except Exception as e:
            self.error = f"{type(e).__name__}: {e}"
            logging.exception(f"uniwidgets {self.cls.__name__}.build(): {e}")
            self._need_build = False
            return
        self.error = ""
        self.build_deps = rec["v"]
        self.root = root
        self.nodes = list(root.walk())
        self.by_sym = {}
        self.uses_monitors = bool(rec["m"]) or bool(self.events["monitor"])
        for i, n in enumerate(self.nodes):
            n.id = i
            for c in n.children:
                c.parent = n
            for s in self._syms(n):
                self.by_sym.setdefault(s, []).append(i)
            if n.kind in ("meter", "steps"):
                self.uses_monitors = True
        self.groups = self._assign_groups(root)
        keep = self._changed_state and self._changed_state <= set(self.w.nav.keep_group)
        if self._changed_state and not keep:
            self.group = 0
        elif old_groups and self.group < len(old_groups) and old_groups[self.group] in self.groups:
            self.group = self.groups.index(old_groups[self.group])
        self.group = B.clamp(self.group, 0, max(0, len(self.groups) - 1))
        self._changed_state = set()
        self._need_build = False
        for s in set(self.by_sym) | set(self.build_deps) | set(self.events["change"]):
            self.last[s] = self._raw(s)
        self._draw = {n.id: {"deps": {}, "mons": {}, "t": 0.0, "force": True}
                      for n in self.nodes if n.kind in ("canvas", "plot")}
        self.drawings = {}
        for n in self.nodes:        # (a section's switch columns size a selector by its segments)
            if n.kind == "selector":
                n.n_opts, n.labelled = len(self.options(n)), bool(self.label(n))
        self._layout()
        self.states = {n.id: self._state(n) for n in self.nodes}
        self.stats.add("build", time.perf_counter() - t0)
        self.host.rebuilt(self)
        self._redraw(force=True)
        self._bound = None
        self.bind_knobs()

    def _layout(self):
        if self.root is not None:
            self.scale = L.solve(self.root, self.size[0], self.size[1], self.w.margin)

    @staticmethod
    def _syms(n):
        out = []
        s = n.props.get("sym")
        if s:
            out.append(s)
        if n.props.get("ysym"):
            out.append(n.props["ysym"])
        if n.kind == "plot":
            for h in n.handles:
                out.extend(x for x in (h.x, h.y) if x)
        return out

    def _assign_groups(self, root):
        """Encoder groups: per section, the bound controls by group= key, else in fours"""
        groups = []
        for sec in root.walk():
            if sec.kind not in ("section", "free"):
                continue
            ctl = [n for n in sec.walk() if n is not sec and n.kind in N.BOUND and n.props.get("sym")
                   and self._scope_of(n) is sec]
            keyed, loose = {}, []
            order = []
            for n in ctl:
                n.section = sec
                gk = getattr(n, "group_key", None)
                if gk is None:
                    loose.append(n)
                else:
                    if gk not in keyed:
                        keyed[gk] = []
                        order.append(("k", gk))
                    keyed[gk].append(n)
            chunks = [loose[i:i + 4] for i in range(0, len(loose), 4)]
            # loose chunks go where their first member stands among the keyed groups
            entries = [(ctl.index(keyed[k][0]), keyed[k]) for _, k in order]
            entries += [(ctl.index(c[0]), c) for c in chunks]
            for _, members in sorted(entries, key=lambda e: e[0]):
                gi = len(groups)
                for n in members:
                    n.group = gi
                groups.append([n.props["sym"] for n in members])
        return groups

    @staticmethod
    def _scope_of(n):
        """The Section or Free whose encoder groups hold n"""
        p = n.parent
        while p is not None and p.kind not in ("section", "free"):
            p = p.parent
        return p

    @staticmethod
    def _section_of(n):
        p = n.parent
        while p is not None and p.kind != "section":
            p = p.parent
        return p

    # States

    def _raw(self, sym):
        z = self.zctrls.get(sym)
        return getattr(z, "value", None) if z is not None else None

    def _state(self, n):
        k = n.kind
        z = self.zctrls.get(n.props.get("sym")) if n.props.get("sym") else None
        sel = n.group is not None and n.group == self.group
        if k in ("fader", "knob"):
            return {"f": B.fraction(z) if z is not None else 0.0, "text": B.text(z, n.props.get("fmt")),
                    "avail": z is not None, "sel": sel}
        if k == "toggle":
            return {"on": z is not None and B.value(z) > B.limits(z)[0], "avail": z is not None, "sel": sel}
        if k == "stepper":
            pr = self._press_of(n.id)
            down = pr[1] if pr is not None and pr[1] in (0, 1) else -1
            if z is None:
                return {"text": "N/A", "avail": False, "sel": sel, "dec": False, "inc": False, "down": down}
            cur, wrap = B.value(z), n.props.get("wrap")
            return {"text": B.text(z, n.props.get("fmt")), "avail": True, "sel": sel, "down": down,
                    "dec": bool(wrap) or self._step_of(n, z, -1) != cur, "inc": bool(wrap) or self._step_of(n, z, 1) != cur}
        if k == "selector":
            vals = B.choice_values(z, n.props.get("values")) if z is not None else []
            return {"cur": B.nearest(vals, B.value(z)) if z is not None else -1, "avail": z is not None, "sel": sel}
        if k == "value":
            return {"text": B.text(z, n.props.get("fmt"))}
        if k == "xy":
            zy = self.zctrls.get(n.props.get("ysym"))
            return {"fx": B.fraction(z) if z is not None else 0.5, "fy": B.fraction(zy) if zy is not None else 0.5,
                    "avail": z is not None and zy is not None, "sel": sel}
        if k == "button":
            on = n.props.get("on")
            try:
                on = bool(on()) if callable(on) else bool(on)
            except Exception:
                on = False
            return {"on": on, "down": self._is_down(n)}
        if k == "pad":
            return {"on": self._is_down(n)}
        if k == "momentary":
            p = n.props
            lv = self.source(p["led"], 0.0) if p["led"] is not None else 0.0
            return {"text": self._text_of(p["label"], z), "sub": self._text_of(p["sub"], None, ""),
                    "a": T.led_alpha(lv), "glow": lv >= T.LED_GLOW, "down": n.id in self.latched or self._is_down(n),
                    "latched": n.id in self.latched, "echo": bool(self.source(p["held"], 0.0)) if p["held"] is not None
                    else False, "avail": z is not None}
        if k == "led":
            lv = self.source(n.props["source"], 0.0)
            return {"a": T.led_alpha(lv), "glow": lv >= T.LED_GLOW}
        if k == "encoder":
            p = n.props
            t = self.source(p["turns"], 0.0) if p["turns"] is not None else self._turns.get(n.id, 0)
            return {"angle": round((t * p["deg"]) % 360.0, 1), "text": self._text_of(p["label"], z),
                    "caption": self._text_of(p["caption"], None, ""), "sel": sel, "avail": z is not None}
        if k == "image":
            return {"has": n.id in self.images}
        if k == "tabbar":
            return {"cur": int(getattr(self.w, n.props["bind"], 0) or 0) if n.props.get("bind") else -1}
        if k in ("learn", "options"):
            return {"on": self.tool == k}
        if k == "section":
            return {"sel": any(self.nodes[i].group == self.group for i in self._bound_in(n))}
        if k == "meter":
            v = self.monitors.get(n.props["monitor"], n.props["lo"])
            try:
                v = float(v)
            except (TypeError, ValueError):
                v = n.props["lo"]
            lo, hi = n.props["lo"], n.props["hi"]
            return {"f": B.clamp((v - lo) / (hi - lo), 0.0, 1.0) if hi > lo else 0.0}
        if k == "plot":
            return {"handles": self._handles(n)}
        if k == "steps":
            return self._steps_state(n)
        return {}

    def _text_of(self, t, z, default=None):
        """A label: text, a callable -> text, or None (the controller's name; default)"""
        if callable(t):
            try:
                t = t()
            except Exception:
                t = None
        if t is None:
            if z is None:
                return default if default is not None else ""
            t = getattr(z, "short_name", None) or getattr(z, "name", None) or ""
        return str(t)

    def source(self, src, default=0.0):
        """A Steps source: a monitor symbol, a callable -> value, or a constant (as a float)"""
        try:
            if src is None:
                return default
            if isinstance(src, str):
                v = self.monitors.get(src, default)
            elif callable(src):
                v = src()
            else:
                v = src
            return default if v is None else float(v)
        except Exception:
            return default

    def _steps_state(self, n):
        p = n.props
        cols, nrows = p["cols"], len(n.rows)
        full = (1 << cols) - 1
        off = int(round(self.source(p["offset"], 0)))
        masks, pos, lens = [], [], []
        for r in n.rows:
            masks.append(int(round(self.source(r.mask, 0))) & full)
            ln = self.source(r.length, -1) if r.length is not None else -1
            lens.append(int(B.clamp(round(ln) - off, 0, cols)) if ln >= 0 else cols)
            c = int(round(self.source(r.pos, -1)))
            c = c - off if c >= 0 else -1
            pos.append(c if 0 <= c < cols else -1)
        sel = [-1, -1]
        f = p["selected"]
        if callable(f):
            try:
                rc = f()
                if rc is not None:
                    r, c = int(round(float(rc[0]))), int(round(float(rc[1])))
                    if 0 <= r < nrows and 0 <= c < cols:
                        sel = [r, c]
            except Exception:
                pass
        irow = int(round(self.source(p["intensity_row"], sel[0]))) if p["intensity_row"] is not None else sel[0]
        vel = []
        if p["intensity"] and 0 <= irow < nrows:
            mx = p["intensity_max"] or 1.0
            vel = [round(B.clamp(self.source(s, mx) / mx, 0.0, 1.0), 3) for s in p["intensity"]]
        pr = self._press_of(n.id)
        down = pr[1] if pr is not None and pr[1] is not None else -1
        return {"mask": masks, "pos": pos, "flash": int(round(self.source(p["flash"], 0))) if p["flash"] else 0,
                "dim": int(round(self.source(p["dimmed"], 0))) if p["dimmed"] else 0, "sel": sel, "irow": irow if vel else -1, "vel": vel, "down": down, "len": lens}

    def _tool_state(self, n, st):
        """In learn mode: learning this controller, and its MIDI binding"""
        if self.tool == "learn" and n.kind in N.BOUND:
            z = self.zctrls.get(n.props.get("sym"))
            if z is not None:
                lz = self._learn[1] if self._learn else None
                st["learn"] = lz is z
                st["bind"] = "??" if lz is z else self.host.binding(z)
        return st

    def _bound_in(self, sec):
        return [m.id for m in sec.walk() if m is not sec and m.group is not None and m.section is sec]

    def _handles(self, n):
        out = []
        _, _, w, h = n.rect
        for i, hd in enumerate(n.handles):
            xv = B.value(self.zctrls.get(hd.x), n.x.denorm(0.5)) if hd.x else n.x.denorm(0.5)
            yv = B.value(self.zctrls.get(hd.y), n.y.denorm(0.5)) if hd.y else n.y.denorm(0.5)
            px, py = n.px(xv, yv)
            out.append({"x": B.clamp(px, 0, w), "y": B.clamp(py, 0, h), "color": hd.color or "select",
                        "label": hd.label or ""})
        return out

    @property
    def pressed(self):
        """The newest press ([node id, sub, t, consumed, seq]) or None"""
        return self.presses[next(reversed(self.presses))] if self.presses else None

    def _press_of(self, nid):
        """The newest press on node nid, or None"""
        for p in reversed(self.presses.values()):
            if p[0] == nid:
                return p
        return None

    def _is_down(self, n):
        return self._press_of(n.id) is not None

    def _drag_select(self, n):
        """A drag's value selects its group, unless another node was touched since it started
        (another finger: the group stays with the newest touch, the drag goes on)"""
        p = self._press_of(n.id)
        if p is None or p[4] == self._seq:
            self._select_node(n)

    def _refresh(self, ids):
        changed = []
        for i in ids:
            if 0 <= i < len(self.nodes):
                st = self._tool_state(self.nodes[i], self._state(self.nodes[i]))
                if st != self.states.get(i):
                    self.states[i] = st
                    changed.append(i)
        if changed:
            self.host.changed(self, changed)
        return changed

    # The host's tick (Tk ~32 ms, Qt 50 ms)

    def tick(self):
        if self.processor is None:
            return
        t0 = time.perf_counter()
        now = self.host.now()
        self._run_pulses(now)
        if self._need_build:
            self.rebuild()
        changed_syms = []
        for s, old in list(self.last.items()):
            v = self._raw(s)
            if v != old:
                self.last[s] = v
                changed_syms.append(s)
        if any(s in self.build_deps and self._raw(s) is not None and B.value(self.zctrls[s]) != self.build_deps[s]
               for s in changed_syms):
            self.rebuild()
        elif changed_syms:
            ids = sorted({i for s in changed_syms for i in self.by_sym.get(s, ())})
            self._refresh(ids)
        for s in changed_syms:
            for f in self.events["change"].get(s, ()):
                self._call(f, s, B.value(self.zctrls.get(s)))
        mons = False
        if self.uses_monitors and now >= self._monitor_t:
            self._monitor_t = now + 1.0 / max(0.5, float(self.w.monitor_hz or 10))
            try:
                self.monitors = self.processor.engine.get_monitors_dict() or {}
            except Exception:
                self.monitors = {}
            mons = True
            self._refresh([n.id for n in self.nodes if n.kind == "meter"])
            self._monitor_events()
        self._refresh([n.id for n in self.nodes if n.kind == "steps"])
        self._refresh([n.id for n in self.nodes if n.kind == "button" and callable(n.props.get("on"))])
        self.poll(now)
        self._check_long(now)
        if self.tool == "learn":
            self._watch_learn()
        if self.shown and self._bound is not None and now >= getattr(self, "_knob_check", 0.0):
            # the control screen may have rebound the knobs (its page, a closed options menu)
            self._knob_check = now + 0.5
            get = getattr(self.host.control, "get_zcontroller", None)
            try:
                if callable(get) and tuple(get(i) for i in range(4)) != self._bound:
                    self._bound = None
                    self.bind_knobs()
            except Exception:
                pass
        if self.shown:
            self._follow_page()
        self._redraw(changed_syms=changed_syms, monitors=mons)
        if changed_syms or mons:
            self.stats.add("update", time.perf_counter() - t0)

    # Live nodes: images, lights, momentary releases (every tick; a backend may call poll() more
    # often for a smoother image: the Qt model does, at the images' fps)

    def poll(self, now=None):
        if self.processor is None or not self.nodes:
            return
        now = self.host.now() if now is None else now
        self._run_momentary(now)
        got = []
        for n in self.nodes:
            if n.kind != "image" or now < self._image_t.get(n.id, 0.0):
                continue
            self._image_t[n.id] = now + 1.0 / n.props["fps"]
            try:
                fr = n.props["source"]()
            except Exception as e:
                logging.debug(f"uniwidgets {self.cls.__name__}: image source: {e}")
                fr = None
            old = self.images.get(n.id)
            if fr is None:
                continue
            data, w, h, seq = fr
            if old is None or old[3] != seq or old[1:3] != (w, h):
                self.images[n.id] = (data, int(w), int(h), seq)
                got.append(n.id)
        live = [n.id for n in self.nodes if n.kind in N.LIVE or (n.kind == "image" and n.id in got)]
        self._refresh(live)
        if got:
            self.host.imaged(self, got)

    def has_images(self):
        return any(n.kind == "image" for n in self.nodes)

    def image_fps(self):
        return max([n.props["fps"] for n in self.nodes if n.kind == "image"] or [0])

    # Momentary keys and buttons: value while held, 0 a min_hold after the press at the earliest;
    # latches (a long press, or a press while armed) hold them without a finger

    def _mom_write(self, n, v):
        self.user_set(n.props["sym"], v)

    def _mom_value(self, n):
        v = n.props["value"]
        try:
            return float(v()) if callable(v) else float(v)
        except Exception:
            return 1.0

    def _mom_press(self, n, p):
        nid = n.id
        p[3] = True     # (no tap / long press of its own: the latch is handled here)
        if nid in self.latched:
            del self.latched[nid]       # (a tap lets go: its release writes the 0)
            p.append("unlatch")
            return
        self._mom_zero.pop(nid, None)
        self._mom_t[nid] = p[2]
        self._mom_write(n, self._mom_value(n))
        if self.latch_armed and n.props["latch"]:
            self.latch_armed = False
            self._latch(n)
        elif n.props["long_latch"]:
            p[3] = False    # (a long press may still latch it)

    def _latch(self, n):
        ok = self._call(getattr(self.w, "can_latch", lambda sym: True), n.props["sym"])
        if ok is False:
            return False
        self.latched[n.id] = self.host.now()
        return True

    def _mom_release(self, n, p):
        nid = n.id
        if "unlatch" in p:
            if nid not in self.latched and self._press_of(nid) is None:
                self._mom_write(n, 0)
            return
        if nid in self.latched or self._press_of(nid) is not None:
            return
        due = self._mom_t.get(nid, 0.0) + n.props["min_hold_ms"] / 1000.0
        if self.host.now() >= due:
            self._mom_zero.pop(nid, None)
            self._mom_write(n, 0)
        else:
            self._mom_zero[nid] = due

    def unlatch(self, nid=None):
        """Let go of a latched momentary (nid None: all of them)"""
        ids = list(self.latched) if nid is None else [nid]
        for i in ids:
            if self.latched.pop(i, None) is None:
                continue
            n = self._node(i)
            if n is None or n.kind != "momentary":
                continue
            if self._press_of(i) is None:
                due = self._mom_t.get(i, 0.0) + n.props["min_hold_ms"] / 1000.0
                if self.host.now() >= due:
                    self._mom_write(n, 0)
                else:
                    self._mom_zero[i] = due
            self._refresh([i])

    def _run_momentary(self, now):
        for nid, due in list(self._mom_zero.items()):
            if now >= due:
                del self._mom_zero[nid]
                n = self._node(nid)
                if n is not None and n.kind == "momentary" and nid not in self.latched and self._press_of(nid) is None:
                    self._mom_write(n, 0)
        for nid, t in list(self.latched.items()):
            n = self._node(nid)
            mx = n.props.get("latch_max_ms") if n is not None and n.kind == "momentary" else None
            if mx is not None and now - t >= mx / 1000.0:
                self.unlatch(nid)

    def latch_arm(self, on=None):
        """Arm (or disarm) the latch: the next press on a latchable momentary latches it"""
        self.latch_armed = (not self.latch_armed) if on is None else bool(on)
        return self.latch_armed

    def latched_syms(self):
        return [self.nodes[i].props["sym"] for i in self.latched if 0 <= i < len(self.nodes)]

    # Encoders: detents on a relative port

    def turn(self, nid, d):
        n = self._node(nid)
        if n is None or n.kind != "encoder" or self.tool or not d:
            return
        z = self.zctrls.get(n.props["sym"])
        if z is None:
            return
        d = int(d)
        lo, hi = B.limits(z)
        lo, hi = int(round(lo)), int(round(hi))
        v = int(round(B.value(z)))
        if n.props["wrap"] and hi > lo:
            nv = lo + (v - lo + d) % (hi - lo + 1)
        else:
            nv = int(B.clamp(v + d, lo, hi))
        self._turns[nid] = self._turns.get(nid, 0) + d
        self._drag_select(n)
        self.user_set(n.props["sym"], nv)
        self._refresh([nid])

    def _monitor_events(self):
        for s, fs in self.events["monitor"].items():
            v = self.monitors.get(s)
            if v is None or self._mon_last.get(s) == v:
                continue
            self._mon_last[s] = v
            for f in fs:
                self._call(f, s, v)
        if self._need_build:
            self.rebuild()

    # Trigger ports (zw.pulse): 1, then 0 one hold later; a pulse while one runs queues behind it

    def pulse(self, sym, sec=None):
        z = self.zctrls.get(sym)
        if z is None:
            return False
        lo, hi = B.limits(z)
        gap = PULSE_SEC if sec is None else float(sec)
        now = self.host.now()
        q = self._pulses.setdefault(sym, [])
        if self._host_trigger(z):
            # (zynthian fires it: the 1, its hold and the reset; a 0 written would fire again)
            if q:
                t = q[-1][0]
                q += [(t, hi), (t + gap, None)]
            else:
                z.set_value(hi)
                q.append((now + gap, None))     # (a gap before the next pulse)
            return True
        if q:
            t = q[-1][0]
            q += [(t + gap, hi), (t + 2 * gap, lo)]
        elif B.value(z) > (lo + hi) / 2:
            self._send(z, lo)       # (left high: the plugin needs a 0 before the next 1)
            q += [(now + gap, hi), (now + 2 * gap, lo)]
        else:
            self._send(z, hi)
            q.append((now + gap, lo))
        return True

    @staticmethod
    def _host_trigger(z):
        """A trigger zynthian fires itself (zynthian 2026-12 on, zynthian_controller.get_trigger_rest):
        each set_value off its rest value is one firing, the engine holds it and resets the port"""
        return bool(getattr(z, "is_trigger", False)) and callable(getattr(z, "get_trigger_rest", None))

    @staticmethod
    def _send(z, v):
        """Write v even if the zctrl thinks it holds it: zynthian's trigger controllers
        (pprops:trigger without lv2:toggled) send a value and fall back to their minimum at once,
        so a plain set_value of the 0 would be skipped and the port stay at 1"""
        if getattr(z, "is_trigger", False) and B.value(z) == v:
            lo, hi = B.limits(z)
            z.value = hi if v == lo else lo
        z.set_value(v)

    def _run_pulses(self, now):
        """At most one write per trigger and tick, each held at least PULSE_SEC"""
        for sym, q in list(self._pulses.items()):
            if q and q[0][0] <= now:
                _, v = q.pop(0)
                z = self.zctrls.get(sym)
                if z is None or v is None:
                    pass
                elif self._host_trigger(z):
                    z.set_value(v)
                else:
                    self._send(z, v)
                if q:
                    q[0] = (max(q[0][0], now + PULSE_SEC), q[0][1])
            if not q:
                del self._pulses[sym]

    # Drawing (the escape hatch)

    def _redraw(self, force=False, changed_syms=(), monitors=False):
        if not self._draw:
            return
        now = self.host.now()
        done = []
        for nid, d in self._draw.items():
            n = self.nodes[nid]
            fn = n.props.get("draw")
            need = force or d["force"]
            if not need:
                need = any(s in d["deps"] and B.value(self.zctrls.get(s)) != d["deps"][s] for s in changed_syms)
                if not need and monitors and d["mons"]:
                    need = any(self.monitors.get(m, v) != v for m, v in d["mons"].items())
                if need and now - d["t"] < 1.0 / max(1, n.props.get("fps") or 15):
                    continue
            if not need:
                continue
            t0 = time.perf_counter()
            _, _, w, h = n.rect
            g = Graphics(w, h, self.scale, self.min_text_px)
            if n.kind == "plot":
                self._plot_grid(g, n)
            self._rec = {"v": {}, "m": {}}
            try:
                if callable(fn):
                    fn(g, n)
            except Exception as e:
                logging.exception(f"uniwidgets {self.cls.__name__}: draw: {e}")
            finally:
                rec, self._rec = self._rec, None
            if rec["m"]:
                self.uses_monitors = True
            d.update(deps=rec["v"], mons=rec["m"], t=now, force=False)
            for s in rec["v"]:
                if s not in self.last:
                    self.last[s] = self._raw(s)
            self.drawings[nid] = g.items
            done.append(nid)
            self.stats.add("draw", time.perf_counter() - t0)
        if done:
            self.host.drawn(self, done)

    def _plot_grid(self, g, n):
        _, _, w, h = n.rect
        for xv in n.x.grid_values():
            x = w * n.x.norm(xv)
            g.line(x, 0, x, h, role="grid")
        for yv in n.y.grid_values():
            y = h * (1 - n.y.norm(yv))
            g.line(0, y, w, y, role="zero" if abs(yv) < 1e-9 else "grid")

    # Encoder groups and knobs

    def select_group(self, gi, bind=True):
        if not self.groups:
            return
        gi = int(B.clamp(gi, 0, len(self.groups) - 1))
        if gi != self.group:
            self.group = gi
            self._refresh([n.id for n in self.nodes if n.group is not None or n.kind == "section"])
        if bind:
            self.bind_knobs()

    def _select_node(self, n):
        if n.group is not None:
            self.select_group(n.group)

    def bind_knobs(self):
        """The four knobs follow the selected group (set_zcontroller, in both UIs)"""
        if not self.shown or not self.groups:
            return
        syms = self.groups[self.group] if self.group < len(self.groups) else []
        zs = tuple(self.zctrls.get(syms[i]) if i < len(syms) else None for i in range(4))
        if zs == self._bound:
            return
        self._bound = zs
        control = self.host.control
        if control is None:
            return
        for i, z in enumerate(zs):
            try:
                if z is not None:
                    z.is_dirty = True       # (Tk draws a controller only when it is dirty)
                control.set_zcontroller(i, z)
            except Exception as e:
                logging.debug(f"uniwidgets: set_zcontroller({i}): {e}")

    def _follow_page(self):
        """The user picked a native controller page: select the tab and group that hold it"""
        control = self.host.control
        try:
            info = control.screen_info
            key = tuple(info[:3]) if info else None
        except Exception:
            return
        if self._screen_key is _MISSING:
            self._screen_key = key
            return
        if key == self._screen_key:
            return
        self._screen_key = key
        if self.tool:
            return          # (learn / options modes: the control screen changes pages itself)
        try:
            syms = [self._id_sym.get(id(z)) for z in (control.zcontrollers or [])]
        except Exception:
            return
        syms = {s for s in syms if s}
        if not syms:
            return
        for gi, g in enumerate(self.groups):
            if syms & set(g):
                self.select_group(gi)
                return
        name = self.w.nav.updown
        tab = self._tab_count(name)
        if not tab:
            return
        cur = getattr(self.w, name)
        st = self.w.__dict__.setdefault("_zw_state", {})
        found = None
        for v in range(tab):
            if v == cur:
                continue
            st[name] = v
            try:
                root, _ = self._build_tree()
                root_nodes = list(root.walk())
                for i, n in enumerate(root_nodes):
                    for c in n.children:
                        c.parent = n
                groups = self._assign_groups(root)
            except Exception:
                continue
            finally:
                st[name] = cur
            for gi, g in enumerate(groups):
                if syms & set(g):
                    found = (v, gi)
                    break
            if found:
                break
        if found:
            setattr(self.w, name, found[0])
            self.rebuild()
            self.select_group(found[1])

    def _tab_count(self, name):
        if not name or name == "group":
            return 0
        desc = getattr(type(self.w), name, None)
        if getattr(desc, "count", None):
            return int(desc.count)
        for n in self.nodes:
            if n.kind == "tabbar" and n.props.get("bind") == name:
                return len(n.props["tabs"])
        return 0

    # User changes

    def _call(self, f, *args):
        try:
            return f(*args)
        except Exception as e:
            logging.exception(f"uniwidgets {self.cls.__name__}: {getattr(f, '__name__', f)}: {e}")
            return None

    def user_set(self, sym, value):
        """A change from the user (touch, knob): on_set handlers first"""
        z = self.zctrls.get(sym)
        if z is None:
            return
        handlers = self.events["set"].get(sym)
        write = True
        if handlers:
            write = False
            for f in handlers:
                if self._call(f, sym, value) is True:
                    write = True
        if write:
            B.write(z, value)
        self._after_user()

    def _after_user(self):
        if self._need_build:
            self.rebuild()
            return
        changed = [s for s, old in self.last.items() if self._raw(s) != old]
        # (self.last is updated by tick: on_change handlers still see the change)
        if any(s in self.build_deps and B.value(self.zctrls.get(s)) != self.build_deps[s] for s in changed):
            self.rebuild()
            return
        self._refresh(sorted({i for s in changed for i in self.by_sym.get(s, ())}))
        self._redraw(changed_syms=changed)

    def _node(self, nid):
        return self.nodes[nid] if 0 <= nid < len(self.nodes) else None

    def set_fraction(self, nid, f):
        n = self._node(nid)
        if n is None or n.kind not in ("fader", "knob") or nid in self._suppress or self.tool:
            return
        z = self.zctrls.get(n.props["sym"])
        if z is None:
            return
        self._drag_select(n)
        self.user_set(n.props["sym"], B.from_fraction(z, f, n.props.get("steps")))

    def choose(self, nid, i):
        n = self._node(nid)
        if n is None or n.kind != "selector" or self.tool:
            return
        z = self.zctrls.get(n.props["sym"])
        if z is None:
            return
        vals = B.choice_values(z, n.props.get("values"))
        self._select_node(n)
        if 0 <= i < len(vals):
            self.user_set(n.props["sym"], vals[i])

    def set_xy(self, nid, fx, fy):
        n = self._node(nid)
        if n is None or n.kind != "xy" or nid in self._suppress or self.tool:
            return
        self._drag_select(n)
        for sym, f in ((n.props["sym"], fx), (n.props["ysym"], fy)):
            z = self.zctrls.get(sym)
            if z is not None:
                self.user_set(sym, B.from_fraction(z, f))

    def drag_handle(self, nid, hi, px, py):
        n = self._node(nid)
        if n is None or n.kind != "plot" or not 0 <= hi < len(n.handles) or nid in self._suppress or self.tool:
            return
        hd = n.handles[hi]
        xv, yv = n.value_at(px, py)
        for sym, v in ((hd.x, xv), (hd.y, yv)):
            z = self.zctrls.get(sym) if sym else None
            if z is not None:
                lo, hi_ = B.limits(z)
                v = B.clamp(v, lo, hi_)
                if getattr(z, "is_integer", False):
                    v = round(v)
                self.user_set(sym, v)

    @staticmethod
    def _step_of(n, z, d):
        return B.step_value(z, d, n.props.get("step"), n.props.get("wrap"))

    def step(self, nid, d):
        """A Stepper's - (d < 0) or + (d > 0), d steps"""
        n = self._node(nid)
        if n is None or n.kind != "stepper" or self.tool or not d:
            return
        z = self.zctrls.get(n.props["sym"])
        if z is None:
            return
        self.user_set(n.props["sym"], self._step_of(n, z, d))

    def toggle(self, nid):
        n = self._node(nid)
        if n is None or n.kind != "toggle":
            return
        z = self.zctrls.get(n.props["sym"])
        if z is None:
            return
        lo, hi = B.limits(z)
        self._select_node(n)
        self.user_set(n.props["sym"], lo if B.value(z) > lo else hi)

    def _fire(self, n, f, sub=None):
        if isinstance(f, Pulse):
            for s in f.syms:
                self.pulse(s)
            self._after_user()
        elif f is RESET:
            syms = self._syms(n) if n.kind != "plot" else [s for s in (n.handles[sub].x, n.handles[sub].y) if s] \
                if sub is not None and 0 <= sub < len(n.handles) else []
            for s in syms:
                B.reset(self.zctrls.get(s))
            self._after_user()
        elif callable(f):
            self._call(f)
            self._after_user()

    def press(self, nid, sub=None):
        """A pointer / finger down on a node (sub: the tab, the handle)"""
        n = self._node(nid)
        if n is None:
            return
        now = self.host.now()
        prev_id, prev_t = self._last_tap
        dbl_f = n.on_double
        if n.kind == "plot" and sub is not None and 0 <= sub < len(n.handles):
            dbl_f = n.handles[sub].on_double or dbl_f
        double = dbl_f is not None and prev_id == (nid, sub) and now - prev_t < DOUBLE_SEC
        key = (nid, sub)
        self.presses.pop(key, None)
        self._seq += 1
        p = self.presses[key] = [nid, sub, now, False, self._seq]
        self._last_tap = (key, now)
        if double:
            p[3] = True
            self._last_tap = (None, 0.0)
            self._suppress.add(nid)
            self._fire(n, dbl_f, sub)
            return
        k = n.kind
        delayed = n.on_long is not None or (n.on_double is not None and k in ("button", "toggle"))
        if k == "tabbar" and sub is not None:
            bind = n.props.get("bind")
            if n.on_tap is not None:
                self._call(n.on_tap, int(sub))
                self._after_user()
            elif bind:
                setattr(self.w, bind, int(sub))
                self._after_user()
            return
        if k == "native":
            self.host.collapse()
            return
        if k in ("learn", "options"):
            self.set_tool("" if self.tool == k else k)
            return
        if self.tool and k in N.BOUND | {"plot"}:
            p[3] = True
            sym = n.props.get("sym")
            if k == "plot" and sub is not None and 0 <= sub < len(n.handles):
                sym = n.handles[sub].x or n.handles[sub].y
            if sym and self.zctrls.get(sym) is not None:
                self._tool_tap(n, sym)
            return
        if k == "steps":
            if sub is None or not 0 <= sub < len(n.rows) * n.props["cols"]:
                del self.presses[key]
                return
            self._refresh([nid])
            if n.on_long is None:
                p[3] = True
                self._fire_cell(n, n.on_tap, sub)
            return
        if k == "stepper":
            self._select_node(n)
            if sub in (0, 1):
                p[3] = True
                self._repeat[key] = now + n.props["repeat_ms"] / 1000.0
                self.step(nid, 1 if sub == 1 else -1)
            self._refresh([nid])
            return
        if k == "momentary":
            self._mom_press(n, p)
            self._refresh([nid])
            return
        if k == "encoder":
            self._select_node(n)
            self._refresh([nid])
            return
        if k == "pad":
            self.notes[nid] = n.props["note"]
            self.note(n.props["note"], n.props["vel"])
            self._refresh([nid])
            if n.on_tap:
                self._fire(n, n.on_tap)
            return
        if k in ("fader", "knob", "selector", "xy"):
            self._select_node(n)
        if k == "plot" and sub is not None and 0 <= sub < len(n.handles) and n.handles[sub].on_tap:
            self._fire(n, n.handles[sub].on_tap)
        if delayed:
            self._refresh([nid])
            return
        if k == "toggle":
            self.toggle(nid)
        if n.on_tap is not None:
            self._fire(n, n.on_tap)
        self._refresh([nid])

    def release(self, nid=None, sub=ANY):
        """A finger up: the press on node nid (with sub: that one, e.g. a Steps cell; else the
        node's newest; no nid: the newest press)"""
        if nid is None:
            key = next(reversed(self.presses), None)
        elif sub is ANY:
            key = next((k for k in reversed(self.presses) if k[0] == nid), None)
        else:
            key = (nid, sub)
        p = self.presses.pop(key, None)
        if p is None:
            return
        self._repeat.pop(key, None)
        pid, sub, t, consumed = p[:4]
        if self._press_of(pid) is None:
            self._suppress.discard(pid)
        n = self._node(pid)
        if n is None:
            return
        if n.kind == "pad" and pid in self.notes:
            self.note(self.notes.pop(pid), 0)
        if n.kind == "momentary":
            self._mom_release(n, p)
            self._refresh([pid])
            return
        delayed = n.on_long is not None or (n.on_double is not None and n.kind in ("button", "toggle"))
        if n.kind == "steps":
            if not consumed:
                self._fire_cell(n, n.on_tap, sub)
        elif delayed and not consumed:
            if n.kind == "toggle":
                self.toggle(pid)
            if n.on_tap is not None:
                self._fire(n, n.on_tap)
        self._refresh([pid])

    def release_all(self):
        """Every finger up, every latch let go, every momentary 0 at once (hide, destroy)"""
        self.latch_armed = False
        latched, self.latched = self.latched, {}
        while self.presses:
            self.release()
        for nid in latched:
            n = self._node(nid)
            if n is not None and n.kind == "momentary":
                self._mom_zero.pop(nid, None)
                self._mom_write(n, 0)
        for nid in list(self._mom_zero):
            n = self._node(nid)
            del self._mom_zero[nid]
            if n is not None and n.kind == "momentary":
                self._mom_write(n, 0)
        for nid, note in list(self.notes.items()):
            self.note(note, 0)
        self.notes = {}

    def _check_repeat(self, now):
        """A held Stepper button steps again, every repeat_every ms after repeat_ms"""
        for key, t in list(self._repeat.items()):
            p = self.presses.get(key)
            n = self._node(key[0]) if p is not None else None
            if n is None or n.kind != "stepper" or p[1] not in (0, 1):
                del self._repeat[key]
                continue
            if now >= t:
                self._repeat[key] = max(t + n.props["repeat_every"] / 1000.0, now)
                self.step(n.id, 1 if p[1] == 1 else -1)

    def _check_long(self, now):
        self._check_repeat(now)
        for p in list(self.presses.values()):
            if p[3]:
                continue
            n = self._node(p[0])
            if n is not None and n.kind == "momentary":
                if now - p[2] >= (n.long_ms or 450) / 1000.0:
                    p[3] = True
                    if n.id not in self.latched and self._latch(n):
                        self._refresh([n.id])
                continue
            if n is not None and n.on_long is not None and now - p[2] >= (n.long_ms or 600) / 1000.0:
                p[3] = True
                if n.kind == "steps":
                    self._fire_cell(n, n.on_long, p[1])
                else:
                    self._fire(n, n.on_long)

    def _fire_cell(self, n, f, cell):
        """A Steps cell's callback: f(row, col)"""
        if callable(f) and cell is not None:
            self._call(f, *divmod(int(cell), n.props["cols"]))
            self._after_user()

    # MIDI learn and controller options modes (the header's LearnButton / OptionsButton)

    def set_tool(self, tool):
        if tool == self.tool:
            return
        if self.tool == "learn":
            self._call_control("exit_midi_learn")
        self.tool = tool
        self._learn = None
        self._refresh([n.id for n in self.nodes if n.kind in N.BOUND or n.kind in ("learn", "options")])

    def _call_control(self, name, *args):
        f = getattr(self.host.control, name, None) if self.host.control is not None else None
        if callable(f):
            try:
                f(*args)
                return True
            except Exception as e:
                logging.warning(f"uniwidgets: {name}: {e}")
        return False

    def _slot_of(self, n, sym):
        """The knob slot the controller is bound to (its group selected; else bound to knob 0)"""
        if n.group is not None:
            self.select_group(n.group)
            g = self.groups[self.group]
            if sym in g:
                return g.index(sym)
        self._bound = None
        try:
            self.host.control.set_zcontroller(0, self.zctrls[sym])
        except Exception:
            pass
        return 0

    def _tool_tap(self, n, sym):
        slot = self._slot_of(n, sym)
        if self.tool == "learn":
            mode = getattr(self.host.control, "midi_learning", 0) or 1
            self._call_control("midi_learn", slot, mode)
            self._watch_learn()
        elif self.tool == "options":
            self._call_control("controller_options", slot)

    def _watch_learn(self):
        ctl = self.host.control
        try:
            mode = int(getattr(ctl, "midi_learning", 0) or 0)
            lz = ctl.zyngui.state_manager.get_midi_learn_zctrl() if mode else None
        except Exception:
            mode, lz = 0, None
        cur = (mode, lz)
        if cur != self._learn:
            self._learn = cur
            self._refresh([n.id for n in self.nodes if n.kind in N.BOUND])

    # Knobs, switches, CUIAs

    def zynpot(self, i, d):
        if i not in (0, 1, 2, 3):
            return False
        if not self.groups:
            return False
        syms = self.groups[self.group]
        if i >= len(syms) or not d:
            return True
        sym = syms[i]
        z = self.zctrls.get(sym)
        if z is None:
            return True
        n = self.nodes[self.by_sym[sym][0]] if self.by_sym.get(sym) else None
        k = n.kind if n is not None else "fader"
        if k == "toggle":
            lo, hi = B.limits(z)
            self.user_set(sym, hi if d > 0 else lo)
        elif k == "encoder":
            self.turn(n.id, d)
        elif k == "stepper":
            self.user_set(sym, self._step_of(n, z, d))
        elif k == "selector" or (k == "fader" and n.props.get("steps")):
            vals = B.choice_values(z, n.props.get("values") if k == "selector" else n.props.get("steps"))
            cur = B.nearest(vals, B.value(z))
            self.user_set(sym, vals[int(B.clamp(cur + (1 if d > 0 else -1), 0, len(vals) - 1))])
        else:
            try:
                z.nudge(d)
            except Exception:
                lo, hi = B.limits(z)
                B.write(z, B.clamp(B.value(z) + d * (hi - lo) / 100, lo, hi))
            self._after_user()
        return True

    def switch(self, i, t):
        f = getattr(self.w, "switch", None)
        if callable(f):
            return bool(self._call(f, i, t))
        return False

    def cuia(self, name, params=None):
        name = name.lower()
        if name == "back" and self.tool:
            self.set_tool("")
            return True
        if name == "back" and (self.latched or self.latch_armed):
            self.latch_armed = False
            self.unlatch()
            return True
        f = getattr(self.w, "cuia_" + name, None)
        if callable(f):
            r = self._call(f, params)
            if r:
                self._after_user()
                return True
        nav = self.w.nav
        step = {"arrow_up": -1, "arrow_down": 1, "arrow_left": -1, "arrow_right": 1,
                "arrow_prev": -1, "arrow_next": 1}.get(name)
        if step is None:
            return False
        target = nav.updown if name in ("arrow_up", "arrow_down") else nav.leftright
        if not target:
            return False
        if target == "group":
            if self.groups:
                self.select_group((self.group + step) % len(self.groups))
            return True
        n = self._tab_count(target) or 0
        cur = int(getattr(self.w, target, 0) or 0)
        if n:
            setattr(self.w, target, (cur + step) % n)
        else:
            setattr(self.w, target, max(0, cur + step))
        self._after_user()
        return True

    # Static view properties (labels, options) the backends draw

    def label(self, n):
        lb = n.props.get("label")
        if lb is None and n.props.get("sym"):
            z = self.zctrls.get(n.props["sym"])
            lb = getattr(z, "short_name", None) or getattr(z, "name", None) or n.props["sym"]
        return str(lb) if lb is not None else ""

    def marks(self, n):
        """A fader's scale-point marks: [(fraction, label)] (uniwidgets.core.marks)"""
        if n.kind != "fader":
            return []
        sym = n.props.get("sym")
        if self._ports is None:
            self._ports = M.port_info(self.processor, self.zctrls)
        return M.fader_marks(n, self.zctrls.get(sym), self._ports.get(sym))

    def accent(self, n):
        """A control's accent: its own, else its section's, else the theme's select"""
        a = n.props.get("accent")
        if a is None:
            p = n.parent
            while p is not None and p.kind != "section":
                p = p.parent
            a = p.props.get("accent") if p is not None else None
        return a or "select"

    def options(self, n):
        o = n.props.get("options")
        if o:
            return [str(x) for x in o]
        z = self.zctrls.get(n.props.get("sym"))
        if z is None:
            return [str(v) for v in (n.props.get("values") or [])]
        vals = B.choice_values(z, n.props.get("values"))
        lb = B.labels(z)
        if len(lb) == len(vals):
            return lb
        return [str(int(v)) if float(v).is_integer() else str(v) for v in vals]

    # Hit testing for raw pointer events (the Tk backend; Qt's QML sends the semantic calls)

    def hit(self, x, y):
        """The topmost interactive node at x, y"""
        for n in reversed(self.nodes):
            if not n.interactive:
                continue
            nx, ny, nw, nh = n.rect
            if nx <= x <= nx + nw and ny <= y <= ny + nh:
                return n
        return None
