# SPDX-License-Identifier: GPL-3.0-or-later
"""The declaration side: zw.Widget (the class a widget file derives), zw.state, zw.Nav, the event
decorators and zw.export. A Widget instance is driven by a runtime (runtime.Instance), which
the host UI's backend creates; the widget's methods below forward to it."""

import sys

API = (0, 7)        # the declaration API this library implements: (major, minor); 0.x until it is frozen


class state:
    """A per-instance state field (tab = zw.state(0)); setting it rebuilds the tree. count: the
    number of values the arrows cycle through (default: the tabs of a TabBar bound to it)"""

    def __init__(self, default=0, count=None):
        self.default = default
        self.count = count
        self.name = None

    def __set_name__(self, owner, name):
        self.name = name

    def __get__(self, obj, owner=None):
        if obj is None:
            return self
        return obj.__dict__.get("_zw_state", {}).get(self.name, self.default)

    def __set__(self, obj, value):
        st = obj.__dict__.setdefault("_zw_state", {})
        if st.get(self.name, self.default) == value:
            return
        st[self.name] = value
        rt = obj.__dict__.get("_rt")
        if rt is not None:
            rt.state_changed(self.name, value)


class Nav:
    """The arrows: updown / leftright = a state field name (cycles it), "group" (the encoder
    groups) or None (not handled). keep_group: states whose change keeps the selected group
    (by index); any other state change selects the first group of the new tree."""

    def __init__(self, updown="tab", leftright="group", keep_group=()):
        self.updown, self.leftright = updown, leftright
        self.keep_group = tuple(keep_group)


def _mark(kind, syms):
    def deco(f):
        f.__dict__.setdefault("_zw_events", []).append((kind, tuple(syms)))
        return f
    return deco


def on_set(*syms):
    """A user change of these controllers (touch, knob) before it is written: f(self, sym, value);
    return True to have the library write it as well"""
    return _mark("set", syms)


def on_change(*syms):
    """After any change of these controllers (also MIDI, presets): f(self, sym, value)"""
    return _mark("change", syms)


def on_monitor(*syms):
    """After a monitor (an output port) changed, as polled (monitor_hz), and once when first
    read: f(self, sym, value)"""
    return _mark("monitor", syms)


def on_state(*names):
    """After a state field changed: f(self, name, value)"""
    return _mark("state", names)


class _Reset:
    """on_double=zw.reset: the node's controller(s) back to their defaults"""

    def __repr__(self):
        return "zw.reset"


reset = _Reset()


class Pulse:
    """on_tap=zw.pulse("clear"): a trigger port's rising edge (see Widget.pulse)"""

    def __init__(self, syms):
        self.syms = tuple(syms)

    def __repr__(self):
        return f"zw.pulse{self.syms!r}"


def pulse(*syms):
    """on_tap=zw.pulse(sym, ...): pulse these trigger ports (1, then 0 one hold later)"""
    return Pulse(syms)


def select(widget, **states):
    """on_tap=zw.select(self, band=1): set state fields"""
    def f():
        for k, v in states.items():
            setattr(widget, k, v)
    return f


class Widget:
    """Derive, set title / nav / tables, write build(self) -> node tree."""

    API = API
    title = ""
    nav = Nav()
    monitor_hz = 10
    multi_instance = True
    hide_on_select = True
    # False (API 0.7): zynthian's control screen hides its controller column while the widget is
    # shown, the widget gets the full width (zynthian's SIDEBAR; older zynthian keeps the column)
    sidebar = True
    margin = 4

    def build(self):
        raise NotImplementedError

    # Optional: map symbols -> zctrls yourself (default: processor.controllers_dict)
    def resolve(self, processor):
        try:
            return dict(processor.controllers_dict)
        except (AttributeError, TypeError):
            return {}

    def note_chan(self):
        """The MIDI channel (0-based) of self.note() / pads (default: the processor's)"""
        ch = getattr(self.processor, "midi_chan", None)
        try:
            ch = int(ch)
        except (TypeError, ValueError):
            return 0
        return ch if 0 <= ch < 16 else 0

    # Values and actions (forwarded to the runtime)

    @property
    def processor(self):
        rt = self.__dict__.get("_rt")
        return rt.processor if rt else None

    def midi_fed(self):
        """Whether the chain routes MIDI to this processor (an audio effect with a MIDI input:
        notes from the chain's MIDI tools, or its MIDI input where the host routes it): True or
        False, None when unknown (no host, or a processor the chain's routes don't list)"""
        p = self.processor
        chain = getattr(p, "chain", None)
        routes = getattr(chain, "midi_routes", None)
        name = getattr(getattr(p, "engine", None), "jackname", None)
        if not isinstance(routes, dict) or name is None or name not in routes:
            return None
        return bool(routes[name])

    def sample_rate(self, default=48000.0):
        """The sample rate this instance's plugin runs at (API 0.4): the processor's own
        (standalone: the ParamModel's), else zw.sample_rate(default)"""
        f = getattr(self.processor, "sample_rate", None)
        try:
            r = float(f()) if callable(f) else 0.0
        except (TypeError, ValueError):
            r = 0.0
        if r > 0:
            return r
        from uniwidgets.core.bundle import sample_rate
        return sample_rate(default)

    def plugin_uri_of(self):
        """The URI of this instance's plugin (the processor's engine), else the class' plugin_uri"""
        return getattr(getattr(self.processor, "engine", None), "plugin_url", None) or getattr(self, "plugin_uri", None)

    def plugin_file(self, name, bundle=None):
        """A file of this instance's plugin bundle, or None (API 0.4): the processor's own resolver
        (standalone: the ParamModel's), else zw.plugin_file(uri, name, bundle)"""
        f = getattr(self.processor, "plugin_file", None)
        if callable(f):
            try:
                r = f(name)
            except Exception:
                r = None
            if r:
                return r
        from uniwidgets.core.bundle import plugin_file
        return plugin_file(self.plugin_uri_of(), name, bundle)

    def plugin_pid(self):
        """The process id of this instance's plugin host (API 0.6), for data a plugin shares
        outside its ports (a shared memory file named by its pid): the processor's own pid()
        (uniwidgets.standalone: the model's, e.g. the jalv of an Lv2Model), else zynthian's
        processor.engine.proc.pid; None when there is none (a board-backed model, tests)"""
        p = self.processor
        f = getattr(p, "pid", None)
        if callable(f):
            try:
                v = f()
                if v:
                    return int(v)
            except Exception:
                pass
        try:
            v = p.engine.proc.pid
            return int(v) if v else None
        except Exception:
            return None

    # Latches of momentary keys and buttons (zw.Momentary, API 0.6)

    def can_latch(self, sym):
        """Override to refuse a latch (a guard against holds that a firmware treats as
        destructive): return False and the control acts as a plain momentary"""
        return True

    def latch_arm(self, on=None):
        """Arm the latch (on=None toggles): the next pressed momentary stays held until tapped
        again. Returns whether it is armed"""
        return self._rt.latch_arm(on)

    @property
    def latch_armed(self):
        return self._rt.latch_armed

    def latched(self):
        """The symbols of the latched momentaries"""
        return self._rt.latched_syms()

    def unlatch(self, sym=None):
        """Let go of the latched momentary on sym (None: all)"""
        rt = self._rt
        if sym is None:
            rt.unlatch()
            return
        for nid in list(rt.latched):
            if rt.nodes[nid].props.get("sym") == sym:
                rt.unlatch(nid)

    def zctrl(self, sym):
        return self._rt.zctrl(sym)

    def value(self, sym, default=0.0):
        return self._rt.read(sym, default)

    def values(self, *syms):
        return tuple(self._rt.read(s, 0.0) for s in syms)

    def set(self, sym, value):
        return self._rt.write(sym, value)

    def monitor(self, sym, default=0.0):
        return self._rt.read_monitor(sym, default)

    def note(self, note, vel=100):
        self._rt.note(note, vel)

    def pulse(self, sym, sec=None):
        """A trigger port's rising edge: 1 now, 0 after a hold (60 ms; a hold in seconds: sec), so
        the plugin sees the 1 in one run() and the 0 in a later one; a 0 first if it was left high;
        a pulse while one runs queues behind it"""
        return self._rt.pulse(sym, sec)

    def collapse(self):
        self._rt.host.collapse()

    def now(self):
        """The host's clock (seconds, monotonic; the tests' fake clock)"""
        return self._rt.host.now()

    @property
    def group(self):
        return self._rt.group

    def select_group(self, i):
        self._rt.select_group(i)


def _api_ok(api):
    try:
        major, minor = api
    except (TypeError, ValueError):
        return False
    return major == API[0] and minor <= API[1]


def check_api(cls):
    api = getattr(cls, "API", None)
    mod = sys.modules.get(cls.__module__)
    api = getattr(mod, "API", api) if mod is not None and api is API else api
    if not _api_ok(api):
        raise RuntimeError(f"{cls.__name__} needs uniwidgets API {api}, this uniwidgets has {API[0]}.{API[1]}")


def _tk_ui():
    """The Tk UI is running (real tkinter loaded and zynthian's Tk widget base importable)"""
    tk = sys.modules.get("tkinter")
    if tk is None or not hasattr(tk, "Tk") or getattr(tk, "_uniwidgets_standin", False):
        return False
    try:
        import zyngui.zynthian_widget_base  # noqa: F401
        return True
    except Exception:
        return False


def export(cls):
    """The module's widget class for zynthian: a Tk widget (zynthian_widget_base subclass) in the
    Tk UI; elsewhere a placeholder that makes one on first use. Both carry __zw_decl__ (the Qt
    hook draws the declaration natively). Also sets the module's MULTI_INSTANCE."""
    if not (isinstance(cls, type) and issubclass(cls, Widget)):
        raise TypeError("zw.export needs a zw.Widget subclass")
    check_api(cls)
    try:
        g = sys._getframe(1).f_globals
        g.setdefault("MULTI_INSTANCE", bool(cls.multi_instance))
        if "API" in g and getattr(cls, "API", API) is API:
            cls.API = g["API"]
            check_api(cls)
    except (AttributeError, ValueError):
        pass
    if _tk_ui():
        from uniwidgets.tk import make_class
        return make_class(cls)

    class Export:
        __zw_decl__ = cls

        def __new__(klass, *args, **kw):
            from uniwidgets.tk import make_class
            return make_class(cls)(*args, **kw)

    Export.__name__ = Export.__qualname__ = f"zynthian_widget_{cls.__name__}"
    Export.__module__ = cls.__module__
    return Export


def declaration(obj):
    """The zw.Widget class behind an exported object (or a module), None if it isn't one"""
    d = getattr(obj, "__zw_decl__", None)
    if d is not None:
        return d
    if hasattr(obj, "__dict__") and type(obj).__name__ == "module":
        for v in vars(obj).values():
            d = getattr(v, "__zw_decl__", None)
            if d is not None:
                return d
    return None
