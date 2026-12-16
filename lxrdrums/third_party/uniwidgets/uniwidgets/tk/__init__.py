# SPDX-License-Identifier: GPL-3.0-or-later
"""The Tk backend: a declaration as a zynthian Tk widget (a zynthian_widget_base subclass, which
zynthian_gui_control creates like any widget). Canvas items are created once per build and kept;
a value change is a coords / itemconfigure of that component's items. Colours come from
zynthian_gui_config (the roles table below). The only module of uniwidgets that imports tkinter."""

import logging
import re
import threading

from uniwidgets.core import layout as L
from uniwidgets.core import theme as T
from uniwidgets.core.draw import CanvasDiff
from uniwidgets.core.gestures import Pointer
from uniwidgets.core.runtime import Host, Instance

_classes = {}
_DECIMAL = re.compile(r"^(\D*?)(-?\d+\.\d+)(.*)$")     # a value text with decimals: before, number, after
BOUND_KINDS = {"fader", "knob", "toggle", "selector", "xy", "stepper", "encoder"}


def role_table(cfg):
    """The roles in zynthian_gui_config's palette (derived shades where Tk has none)"""
    def g(name, default):
        v = getattr(cfg, name, None)
        return v if isinstance(v, str) and v.startswith("#") and len(v) in (4, 7) else default
    bg = g("color_bg", "#000000")
    panel_bg = g("color_panel_bg", "#3a424d")
    tx = g("color_tx", "#ffffff")
    tx_off = g("color_tx_off", "#e0e0e0")
    on = g("color_on", "#ff0000")
    panel = T.blend(bg, panel_bg, 0.3)
    return {
        "background": bg, "panel": panel, "panel_line": g("color_panel_hl", "#2a323d"), "text": tx,
        "text_off": tx_off, "label": T.blend(bg, tx_off, 0.5), "accent": on, "select": on,
        "select_text": tx, "frame_active": tx, "button": panel_bg, "button_text": tx_off, "on_text": bg,
        "line": "#5a9ef0", "fill": "#203a58", "bar": "#3a78c0", "grid": "#2e4a2e", "zero": "#808080",
        "meter_low": g("color_hl", "#40b040"), "meter_high": g("color_error", "#e04040"),
        "bypass": "#b0b0b0", "track": T.blend(panel, "#ffffff", 0.12), "divider": "#666666",
        # semantic roles: zynthian's status colours (the mixer's mute red, MIDI learn yellow for
        # solo), the control grid's section colours as the groups
        "mute": "#cc0000", "solo": g("color_ml", "#f0f000"), "active": on, "warning": g("color_warn", "#ff9000"),
        "alert": g("color_error", "#ff0000"), "play": g("color_hl", "#00c000"),
        "record": g("color_low_on", "#b00000"), "value": tx, "host": tx,
        **{f"group_{i + 1}": c for i, c in enumerate(_GROUP_COLORS)},
    }


# group_1 .. group_6 (zynthian_control_grid_data's section colours, and its chain colour)
_GROUP_COLORS = ("#5a9ef0", "#f49500", "#03a598", "#c44795", "#f45c51", "#d8d8d8")


def _main_thread():
    return threading.current_thread() is threading.main_thread()


class _TkHost(Host):
    """The view's side. zynthian calls some widget methods from other threads (show_widget ->
    set_processor from the CUIA thread, zynpot_cb from the zynpot thread); Tk calls from there
    are marshalled by tkinter and can crash the UI (Python 3.14: a segfault in Tcl_ServiceEvent
    on create_polygon). So canvas work off the main thread is queued and done by the next
    refresh_gui (zynthian's 32 ms loop on the main thread)."""

    def __init__(self, widget):
        self.widget = widget
        self.control = widget.zyngui_control
        self.pending_rebuild = False
        self.pending_ids = set()
        self.pending_draw = set()
        self.pending_images = set()

    def collapse(self):
        """Z: the native controller pages (hide the widget; the next page shown brings it back)"""
        ctl = self.control
        try:
            ctl.hide_widgets()
            for c in getattr(ctl, "zgui_controllers", ()):
                c.enable(True)
        except Exception as e:
            logging.warning(f"uniwidgets: collapse: {e}")

    def rebuilt(self, rt):
        if not _main_thread():
            self.pending_rebuild = True
            return
        self.pending_rebuild = False
        self.pending_ids.clear()
        self.pending_draw.clear()
        self.widget.view.rebuild(rt)

    def changed(self, rt, ids):
        if not _main_thread():
            self.pending_ids.update(ids)
            return
        self.widget.view.update(rt, ids)

    def drawn(self, rt, ids):
        if not _main_thread():
            self.pending_draw.update(ids)
            return
        self.widget.view.draw(rt, ids)

    def imaged(self, rt, ids):
        if not _main_thread():
            self.pending_images.update(ids)
            return
        self.widget.view.image(rt, ids)

    def flush(self, rt):
        """The canvas work queued off the main thread (call on the main thread)"""
        if self.pending_rebuild:
            self.rebuilt(rt)
            return
        ids, self.pending_ids = sorted(self.pending_ids), set()
        draw, self.pending_draw = sorted(i for i in self.pending_draw if i in rt.drawings), set()
        if ids:
            self.widget.view.update(rt, ids)
        if draw:
            self.widget.view.draw(rt, draw)
        imgs, self.pending_images = sorted(self.pending_images), set()
        if imgs:
            self.widget.view.image(rt, imgs)


class View:
    """The canvas items of one instance"""

    TAG = "zw"

    def __init__(self, canvas, colors, family, font_factory):
        self.cv = canvas
        self.colors = colors
        self.family = family
        self._font = font_factory
        self._fonts = {}
        self.items = {}         # node id -> {name: item id or [ids]}
        self.photos = {}        # image node id -> (the frame's PhotoImage, the shown one, scale)
        self.diffs = {}         # node id -> CanvasDiff
        self.creates = 0
        self.updates = 0

    # helpers

    def c(self, role, default="text"):
        return T.resolve(role, self.colors, default)

    def font(self, px, bold=False):
        px = max(6, int(round(px)))
        key = (px, bold)
        f = self._fonts.get(key)
        if f is None:
            f = self._font(family=self.family, size=-px, weight="bold" if bold else "normal")
            self._fonts[key] = f
        return f

    def fit(self, text, px, width, bold=False, minimum=7):
        """A font that fits text into width (QML's HorizontalFit)"""
        return self._fit(text, px, width, bold, minimum)[0]

    def _fit(self, text, px, width, bold=False, minimum=7):
        """(font, px): fit's font and its pixel size"""
        f = self.font(px, bold)
        try:
            w = f.measure(text)
        except Exception:
            return f, px
        if w > width > 0:
            px = max(minimum, px * width / w)
            f = self.font(px, bold)
            while px > minimum and f.measure(text) > width:
                px -= 1
                f = self.font(px, bold)
        return f, px

    def fit_text(self, text, px, width, height=None, bold=False, minimum=6):
        """(text, font) that fit width (QML's Text.Fit): one line shrunk, or two lines at the space
        nearest the middle when that is larger (height permitting); still too wide at the minimum:
        elided at the right (Qt's ElideRight; Tk doesn't clip canvas text)"""
        text = text or ""
        f, fpx = self._fit(text, px, width, bold, minimum)
        best = (text, f, fpx)
        words = text.split(" ")
        if len(words) > 1 and height:
            k = min(range(1, len(words)), key=lambda i: abs(len(" ".join(words[:i])) - len(" ".join(words[i:]))))
            lines = [" ".join(words[:k]), " ".join(words[k:])]
            try:
                longest = max(lines, key=lambda t: self.font(px, bold).measure(t))
                f2, px2 = self._fit(longest, min(px, height / 2.5), width, bold, minimum)
                if px2 > fpx + 0.5:
                    best = ("\n".join(lines), f2, px2)
            except Exception:
                pass
        text, f = best[0], best[1]
        try:
            if width > 0 and "\n" not in text and f.measure(text) > width:
                while len(text) > 1 and f.measure(text + "\u2026") > width:
                    text = text[:-1]
                text = text.rstrip() + "\u2026"
        except Exception:
            pass
        return text, f

    def _set_fit(self, it, key, text, px, width, bold=False):
        """A value text changed at run time, fitted into width like the labels (fit_text: shrunk to
        6 px at least; a number that still doesn't fit: fewer decimals, rounded, before it is
        elided); Tk doesn't clip canvas text, so a long value ran into its neighbours'
        ("127.0000.000" under eDrumSynth's faders). Measured only when it changes"""
        if it.get(key + "_text") == text:
            return
        it[key + "_text"] = text
        t, f = self.fit_text(text, px, width, None, bold)
        m = _DECIMAL.match(text) if t != text else None
        if m:
            pre, num, post = m.groups()
            for k in range(len(num.split(".")[1]) - 1, -1, -1):
                s = f"{pre}{float(num):.{k}f}{post}"
                t2, f2 = self.fit_text(s, px, width, None, bold)
                if t2 == s:
                    t, f = t2, f2
                    break
        self.cv.itemconfigure(it[key], text=t, font=f)

    def _new(self, kind, *args, **kw):
        self.creates += 1
        return getattr(self.cv, "create_" + kind)(*args, tags=self.TAG, **kw)

    def _text(self, rect, text, color, px, bold=False, anchor="center"):
        x, y, w, h = rect
        text, f = self.fit_text(text, px, w - 4, h, bold)
        ax = {"center": x + w / 2, "w": x + 2, "e": x + w - 2}[anchor]
        return self._new("text", ax, y + h / 2, text=text, fill=color, font=f, anchor=anchor,
                         justify={"center": "center", "w": "left", "e": "right"}[anchor])

    # build

    def rebuild(self, rt):
        self.cv.delete(self.TAG)
        self.items = {}
        self.photos = {}
        self.diffs = {}
        self.creates = 0
        for n in rt.nodes:
            f = getattr(self, "_mk_" + n.kind, None)
            if f is not None:
                self.items[n.id] = f(rt, n) or {}
                if n.kind in BOUND_KINDS:
                    x, y, w, h = n.rect
                    self.items[n.id]["bind"] = self._new("text", x + w - 3, y + 3, text="", anchor="ne",
                                                         fill=self.c("select"), font=self.font(max(8, 9 * rt.scale)))
        self.update(rt, [n.id for n in rt.nodes])
        self.draw(rt, list(rt.drawings))
        self.image(rt, list(rt.images))

    def update(self, rt, ids):
        for i in ids:
            n = rt.nodes[i] if 0 <= i < len(rt.nodes) else None
            if n is None or i not in self.items:
                continue
            f = getattr(self, "_up_" + n.kind, None)
            st = rt.states.get(i, {})
            if f is not None:
                f(rt, n, st, self.items[i])
            it = self.items[i]
            if "bind" in it:
                self.cv.itemconfigure(it["bind"], text=st.get("bind", ""))
                if st.get("learn") and "frame" in it:
                    self.cv.itemconfigure(it["frame"], outline=self.c("select"), width=3)
                elif "frame" in it:
                    self.cv.itemconfigure(it["frame"], width=2)

    def draw(self, rt, ids):
        for i in ids:
            n = rt.nodes[i]
            items = rt.drawings.get(i)
            if items is None:
                continue
            d = self.diffs.get(i)
            if d is None:
                d = self.diffs[i] = CanvasDiff(self.cv, self.colors, {"font": self.family, "text_font": self.family},
                                               tag=self.TAG)
            created = d.creates
            d.apply(items, n.rect[0], n.rect[1])
            z = self.items.get(i, {}).get("z")
            if z is not None and d.creates != created:
                # (a Canvas node's items at its place in the build order, not on top of the nodes after it)
                below = z
                for iid in d.ids:
                    self.cv.tag_raise(iid, below)
                    below = iid
            for hid in self.items.get(i, {}).get("handles", []):
                for iid in hid:
                    self.cv.tag_raise(iid)

    def image(self, rt, ids):
        """New frames of image nodes: a PhotoImage per node from PPM data (no PIL), zoomed by an
        integer (Tk's copy -zoom) where layout.image_geom picks one; a smooth scale through PIL
        when it is there, else the largest integer zoom that fits"""
        for i in ids:
            fr = rt.images.get(i)
            it = self.items.get(i)
            if fr is None or it is None or i >= len(rt.nodes):
                continue
            n = rt.nodes[i]
            data, w, h, _ = fr
            x, y, gw, gh, smooth = L.image_geom(n.rect, w, h, n.props["smooth"], n.props["snap"])
            k = gw / w if w else 1.0
            src, shown, sk = self.photos.get(i, (None, None, None))
            try:
                if src is None:
                    import tkinter
                    src = tkinter.PhotoImage(master=self.cv, width=w, height=h)
                put_rgb(src, data, w, h)
                if smooth or abs(k - round(k)) > 1e-6:
                    shown = _smooth_photo(self.cv, data, w, h, gw, gh, shown)
                    if shown is None:       # (no PIL: the largest integer zoom that fits)
                        k = max(1, int(k)) if k >= 1 else 1
                        shown = _zoom(self.cv, src, k, shown if sk == k else None)
                        x, y = n.rect[0] + (n.rect[2] - w * k) / 2, n.rect[1] + (n.rect[3] - h * k) / 2
                else:
                    k = int(round(k))
                    shown = src if k == 1 else _zoom(self.cv, src, k, shown if sk == k else None)
                self.photos[i] = (src, shown, k)
                self.cv.coords(it["img"], x, y)
                self.cv.itemconfigure(it["img"], image=shown, state="normal")
                self.cv.itemconfigure(it["label"], state="hidden")
                self.updates += 1
            except Exception as e:
                logging.debug(f"uniwidgets: image: {e}")

    def accent(self, rt, n):
        return rt.accent(n)

    def _frame(self, n):
        x, y, w, h = n.rect
        return self._new("rectangle", x, y, x + w, y + h, outline="", width=2, fill="")

    def _button(self, rect, text, px=None):
        x, y, w, h = rect
        px = px or max(10, min(h * 0.34, 22))
        r = self._new("rectangle", x, y, x + w, y + h, fill=self.c("button"), outline=self.c("panel_line"), width=1)
        t = self._text(rect, text, self.c("text_off"), px)
        return [r, t]

    def _style_button(self, ids, on, accent, dimmed=False, down=False, off=None):
        r, t = ids
        a = self.c(accent)
        if off is None:
            off = self.c("text_off") if T.off_neutral(accent) else a   # state roles: neutral while off
        fill = a if on else (T.blend(self.c("button"), "#000000", 0.25) if down else self.c("button"))
        self.cv.itemconfigure(r, fill=fill, outline=a if on else (off if not dimmed else self.c("panel_line")),
                              width=2 if on else 1)
        tc = self.c("on_text") if on else (self.c("label") if dimmed else off)
        self.cv.itemconfigure(t, fill=tc)
        self.updates += 2

    # components: _mk_* creates the items, _up_* updates them from the node's state

    def _mk_section(self, rt, n):
        x, y, w, h = n.rect
        b = L.band_height(h)
        bg = self._new("rectangle", x, y, x + w, y + h, fill=self.c("panel"), outline="")
        band = self._new("rectangle", x + 3, y, x + w - 3, y + b, fill=self.c("select"), outline="")
        t = self._text((x + 3, y, w - 6, b), n.props["title"], self.c("select_text"), b * 0.55, bold=True)
        return {"bg": bg, "band": band, "t": t}

    def _up_section(self, rt, n, st, it):
        a = n.props.get("accent")
        if a is None:
            a = "select" if st.get("sel") else "button"
        tr = n.props.get("title_role")
        tc = self.c(tr) if tr else (T.text_on(a, self.colors) if n.props.get("accent") or st.get("sel")
                                     else self.c("text_off"))
        self.cv.itemconfigure(it["band"], fill=self.c(a))
        self.cv.itemconfigure(it["t"], fill=tc)

    def _mk_fader(self, rt, n):
        x, y, w, h = n.rect
        g = L.fader_geom(n.rect, rt.scale)
        it = {"frame": self._frame(n)}
        it["label"] = self._text(g["label"], rt.label(n), self.c("text"), g["fs"], bold=True)
        it["value"] = self._text(g["value"], "", self.c("text_off"), g["fs"] * 0.9)
        sw = g["slot"]
        cx = g["cx"]
        it["slot"] = self._new("rectangle", cx - sw / 2, g["top"], cx + sw / 2, g["bottom"], fill=self.c("track"),
                               outline="")
        it["ticks"] = [self._new("line", x + w * 0.18, g["top"] + i * (g["bottom"] - g["top"]) / 8,
                                 x + w * 0.82, g["top"] + i * (g["bottom"] - g["top"]) / 8, fill=self.c("divider"))
                       for i in range(9)]
        it["fill"] = self._new("rectangle", cx - sw / 2, g["bottom"], cx + sw / 2, g["bottom"], outline="",
                               fill=self.c(self.accent(rt, n)))
        it["marks"] = self._fader_marks(rt, n, g)
        it["cap"] = self._new("rectangle", 0, 0, 1, 1, fill=self.c("button"), outline=self.c(self.accent(rt, n)), width=2)
        it["capline"] = self._new("line", 0, 0, 1, 1, fill=self.c(self.accent(rt, n)), width=2)
        it["g"] = g
        return it

    def _fader_marks(self, rt, n, g):
        """Scale-point marks (uniwidgets.core.marks): a tick across the slot, the label on a box of
        the background centred on the slot next to it; under the cap, over the fill"""
        items = []
        px = L.fader_mark_px(g, 7.0)
        bg = self.c("panel" if n.section is not None or rt._section_of(n) is not None else "background")
        for f, label in rt.marks(n):
            m = L.fader_mark(g, f, px)
            items.append(self._new("line", m["x0"], m["y"], m["x1"], m["y"], fill=self.c("text_off"), width=2))
            if label:
                x, w = n.rect[0], n.rect[2]
                font = self.fit(label, px, w - 8)
                try:
                    tw = min(w - 4, font.measure(label) + 6)
                except Exception:
                    tw = w * 0.6
                cx, ly, lh = g["cx"], m["ly"], m["lh"]
                items.append(self._new("rectangle", cx - tw / 2, ly, cx + tw / 2, ly + lh, fill=bg, outline=""))
                items.append(self._new("text", cx, ly + lh / 2, text=label, fill=self.c("text_off"), font=font,
                                       anchor="center"))
        return items

    def _up_fader(self, rt, n, st, it):
        g = it["g"]
        cv = self.cv
        avail = st.get("avail", True)
        a = self.c(self.accent(rt, n)) if avail else self.c("label")
        yv = g["bottom"] - st.get("f", 0.0) * (g["bottom"] - g["top"])
        cx, sw, cw, ch = g["cx"], g["slot"], g["cap_w"], g["cap"]
        cv.coords(it["fill"], cx - sw / 2, yv, cx + sw / 2, g["bottom"])
        cv.coords(it["cap"], cx - cw / 2, yv - ch / 2, cx + cw / 2, yv + ch / 2)
        cv.coords(it["capline"], cx - cw * 0.35, yv, cx + cw * 0.35, yv)
        self._set_fit(it, "value", st.get("text", ""), g["fs"] * 0.9, g["value"][2] - 4)
        cv.itemconfigure(it["frame"], outline=self.c("frame_active") if st.get("sel") else "")
        cv.itemconfigure(it["fill"], fill=a)
        cv.itemconfigure(it["cap"], outline=a, fill=self.c("button") if avail else self.c("track"))
        cv.itemconfigure(it["capline"], fill=a)
        cv.itemconfigure(it["label"], fill=self.c("text") if avail else self.c("label"))
        self.updates += 1

    def _mk_knob(self, rt, n):
        g = L.knob_geom(n.rect)
        cx, cy, r = g["cx"], g["cy"], g["r"]
        it = {"frame": self._frame(n), "g": g}
        it["label"] = self._text(g["label"], rt.label(n), self.c("text"), g["fs"], bold=True)
        it["value"] = self._text(g["value"], "", self.c("text_off"), g["fs"] * 0.9)
        wd = max(3, r * 0.18)
        it["track"] = self._new("arc", cx - r, cy - r, cx + r, cy + r, start=-45, extent=270, style="arc",
                                outline=self.c("track"), width=wd)
        it["arc"] = self._new("arc", cx - r, cy - r, cx + r, cy + r, start=225, extent=0, style="arc",
                              outline=self.c(self.accent(rt, n)), width=wd)
        return it

    def _up_knob(self, rt, n, st, it):
        f = st.get("f", 0.0)
        self.cv.itemconfigure(it["arc"], extent=-270 * f if f > 0.004 else -1,
                              outline=self.c(self.accent(rt, n)) if st.get("avail", True) else self.c("label"))
        g = it["g"]
        self._set_fit(it, "value", st.get("text", ""), g["fs"] * 0.9, g["value"][2] - 4)
        self.cv.itemconfigure(it["frame"], outline=self.c("frame_active") if st.get("sel") else "")
        self.updates += 1

    def _mk_toggle(self, rt, n):
        return {"frame": self._frame(n), "b": self._button(L.toggle_geom(n.rect), rt.label(n))}

    def _up_toggle(self, rt, n, st, it):
        # (off: outlined in the toggle's own accent, else neutral text, as the Qt backend's offColor)
        own = n.props.get("accent")
        self._style_button(it["b"], st.get("on"), self.accent(rt, n), dimmed=not st.get("avail", True),
                           off=None if own else self.c("text"))
        self.cv.itemconfigure(it["frame"], outline=self.c("frame_active") if st.get("sel") else "")

    def _mk_stepper(self, rt, n):
        label = rt.label(n)
        g = L.stepper_geom(n.rect, bool(label), L.stepper_orientation(n))
        it = {"frame": self._frame(n)}
        if label:
            it["label"] = self._text(g["label"], label, self.c("text"), g["fs"], bold=True)
        bpx = min(g["dec"][3] * 0.6, 26)
        it["dec"] = self._button(g["dec"], "\u2212", px=bpx)
        it["inc"] = self._button(g["inc"], "+", px=bpx)
        vx, vy, vw, vh = g["value"]
        it["vbg"] = self._new("rectangle", vx, vy, vx + vw, vy + vh, fill=self.c("track"), outline="")
        it["value"] = self._new("text", vx + vw / 2, vy + vh / 2, text="", fill=self.c("text"),
                                font=self.font(min(vh * 0.45, 20), True), anchor="center")
        it["vpx"], it["vw"], it["vtext"] = min(vh * 0.45, 20), vw, None
        return it

    def _up_stepper(self, rt, n, st, it):
        avail = st.get("avail", True)
        a = self.accent(rt, n) if avail else "label"
        down = st.get("down", -1)
        for i, k in ((0, "dec"), (1, "inc")):
            can = avail and st.get(k, True)
            self._style_button(it[k], down == i, a if can else "label", dimmed=not can, down=down == i)
        text = st.get("text", "")
        if text != it["vtext"]:
            it["vtext"] = text
            self.cv.itemconfigure(it["value"], text=text, font=self.fit(text, it["vpx"], it["vw"] - 4, True))
        self.cv.itemconfigure(it["value"], fill=self.c("text") if avail else self.c("label"))
        if "label" in it:
            self.cv.itemconfigure(it["label"], fill=self.c("text") if avail else self.c("label"))
        self.cv.itemconfigure(it["frame"], outline=self.c("frame_active") if st.get("sel") else "")
        self.updates += 1

    def _mk_selector(self, rt, n):
        opts = rt.options(n)
        label = rt.label(n)
        g = L.selector_geom(n.rect, len(opts), n.props.get("cols"), bool(label))
        it = {"frame": self._frame(n)}
        if label:
            it["label"] = self._text(g["label"], label, self.c("text"), g["fs"], bold=True)
        it["cells"] = [self._button(c, o, px=min(g["fs"], c[3] * 0.42)) for c, o in zip(g["cells"], opts)]
        return it

    def _up_selector(self, rt, n, st, it):
        cur = st.get("cur", -1)
        avail = st.get("avail", True)
        a = self.accent(rt, n) if avail else "label"
        for i, b in enumerate(it["cells"]):
            self._style_button(b, i == cur, a, dimmed=not avail)
        self.cv.itemconfigure(it["frame"], outline=self.c("frame_active") if st.get("sel") else "")

    def _mk_tabbar(self, rt, n):
        tabs = n.props["tabs"]
        sub = n.props.get("sub") or []
        cells = L.tab_cells(n.rect, len(tabs))
        return {"cells": [self._button(c, t + ("\n" + sub[i] if i < len(sub) and sub[i] else ""))
                          for i, (c, t) in enumerate(zip(cells, tabs))]}

    def _up_tabbar(self, rt, n, st, it):
        for i, b in enumerate(it["cells"]):
            self._style_button(b, i == st.get("cur"), n.props.get("accent") or "select")

    def _mk_button(self, rt, n):
        return {"b": self._button(n.rect, n.props["label"])}

    def _up_button(self, rt, n, st, it):
        self._style_button(it["b"], st.get("on"), n.props.get("accent") or "text", down=st.get("down"))

    def _mk_pad(self, rt, n):
        return {"b": self._button(n.rect, n.props["label"])}

    def _up_pad(self, rt, n, st, it):
        self._style_button(it["b"], st.get("on"), n.props.get("accent") or "meter_low")

    def _mk_native(self, rt, n):
        b = self._button(n.rect, n.props["label"])
        self._style_button(b, False, "host")
        return {}

    def _mk_learn(self, rt, n):
        return {"b": self._button(n.rect, n.props["label"])}

    def _up_learn(self, rt, n, st, it):
        self._style_button(it["b"], st.get("on"), "host")

    _mk_options = _mk_learn
    _up_options = _up_learn

    def _mk_momentary(self, rt, n):
        x, y, w, h = n.rect
        p = n.props
        it = {}
        if p["shape"] == "round":
            it["glow"] = self._new("oval", x - 3, y - 3, x + w + 3, y + h + 3, fill="", outline="", width=3)
            it["cap"] = self._new("oval", x, y, x + w, y + h, fill=self.c(p["face"]), outline=self.c("panel_line"))
        else:
            it["glow"] = self._new("rectangle", x - 3, y - 3, x + w + 3, y + h + 3, fill="", outline="", width=3)
            it["cap"] = self._new("rectangle", x, y, x + w, y + h, fill=self.c(p["face"]), outline=self.c("panel_line"))
        if p["shape"] == "pill":
            it["bar"] = self._new("rectangle", x + w * 0.28, y + h * 0.12, x + w * 0.72, y + h * 0.34,
                                  fill=self.c("background"), outline="")
            it["t"] = self._text((x, y + h * 0.42, w, h * 0.5), "", self.c("text"), min(h * 0.3, w * 0.34, 22), bold=True)
        else:
            it["t"] = self._text((x, y, w, h * (0.62 if p["sub"] else 1)), "", self.c("text"), min(h * 0.34, w * 0.3, 22),
                                 bold=True)
            it["sub"] = self._text((x, y + h * 0.6, w, h * 0.34), "", self.c("label"), min(h * 0.22, 14))
        return it

    def _up_momentary(self, rt, n, st, it):
        p = n.props
        face, light = self.c(p["face"]), self.c(p["color"])
        a = float(st.get("a", 0.0))
        down = st.get("down") or st.get("echo")
        outline = self.c("warning") if st.get("latched") else (self.c("frame_active") if down else
                                                               self.c(p.get("accent") or "panel_line"))
        if p["shape"] == "pill":
            self.cv.itemconfigure(it["cap"], fill=T.blend(face, "#000000", 0.15) if down else face, outline=outline,
                                  width=3 if down or st.get("latched") else 1)
            self.cv.itemconfigure(it["bar"], fill=T.blend(self.c("background"), light, max(0.08, a)),
                                  outline=light if st.get("glow") else "")
            tc = self.c("text")
        else:
            cap = T.blend(face, light, a)
            self.cv.itemconfigure(it["cap"], fill=T.blend(cap, "#000000", 0.15) if down else cap, outline=outline,
                                  width=3 if down or st.get("latched") else 1)
            tc = "#111111" if T.luma(cap) > 0.42 else self.c("text")
            self.cv.itemconfigure(it["sub"], text=st.get("sub", ""),
                                  fill="#2a2a2a" if T.luma(cap) > 0.42 else T.blend(self.c("text_off"), "#000000", 0.25))
        self.cv.itemconfigure(it["glow"], outline=T.blend(self.c("background"), light, 0.5) if st.get("glow") else "")
        th = n.rect[3] * (0.5 if p["shape"] == "pill" else 0.62 if p["sub"] else 1.0)
        text, f = self.fit_text(st.get("text", ""), max(7, min(n.rect[3] * 0.3, 22)), n.rect[2] - 4, th, True)
        self.cv.itemconfigure(it["t"], text=text, fill=tc, font=f)
        self.updates += 3

    def _mk_led(self, rt, n):
        x, y, w, h = n.rect
        sd = min(w, h * (0.6 if n.props.get("label") else 1.0)) * 0.8
        cx, cy = x + w / 2, y + (h * 0.3 if n.props.get("label") else h / 2)
        kind = "oval" if n.props["shape"] == "round" else "rectangle"
        it = {"glow": self._new("oval", cx - sd * 0.9, cy - sd * 0.9, cx + sd * 0.9, cy + sd * 0.9, fill="", outline=""),
              "dot": self._new(kind, cx - sd / 2, cy - sd / 2, cx + sd / 2, cy + sd / 2, outline=self.c("panel_line"))}
        if n.props.get("label"):
            self._text((x, y + h * 0.6, w, h * 0.4), n.props["label"], self.c("label"), h * 0.3)
        return it

    def _up_led(self, rt, n, st, it):
        light = self.c(n.props["color"])
        off = T.blend(self.c("button"), "#000000", 0.4)
        self.cv.itemconfigure(it["dot"], fill=T.blend(off, light, float(st.get("a", 0.0))))
        self.cv.itemconfigure(it["glow"], fill=T.blend(self.c("background"), light, 0.35) if st.get("glow") else "")
        self.updates += 2

    def _mk_encoder(self, rt, n):
        g = L.encoder_geom(n.rect, True, True)
        cx, cy, r = g["cx"], g["cy"], g["r"]
        it = {"frame": self._frame(n),
              "cap": self._new("oval", cx - r, cy - r, cx + r, cy + r, fill=self.c(n.props["face"]),
                               outline=self.c("panel_line"), width=max(1, r * 0.06)),
              "ptr": self._new("line", cx, cy, cx, cy - r, fill=self.c("text"), width=max(2, r * 0.12)),
              "label": self._text(g["label"], "", self.c("text"), g["lh"] * 0.8, bold=True),
              "caption": self._text(g["caption"], "", self.c("value"), g["lh"] * 0.75), "g": g}
        return it

    def _up_encoder(self, rt, n, st, it):
        import math
        g = it["g"]
        a = math.radians(float(st.get("angle", 0.0)))
        cx, cy, r = g["cx"], g["cy"], g["r"]
        self.cv.coords(it["ptr"], cx, cy, cx + r * 0.95 * math.sin(a), cy - r * 0.95 * math.cos(a))
        self._set_fit(it, "label", st.get("text", ""), g["lh"] * 0.8, g["label"][2] - 4, True)
        self._set_fit(it, "caption", st.get("caption", ""), g["lh"] * 0.75, g["caption"][2] - 4)
        self.cv.itemconfigure(it["frame"], outline=self.c("frame_active") if st.get("sel") else "")
        self.updates += 4

    def _mk_canvas(self, rt, n):
        # a hidden marker: the drawing callback's items are stacked right above it (draw)
        return {"z": self._new("rectangle", 0, 0, 0, 0, outline="", fill="", state="hidden")}

    def _mk_image(self, rt, n):
        x, y, w, h = n.rect
        self._new("rectangle", x, y, x + w, y + h, fill=self.c(n.props["bg"]), outline="")
        return {"img": self._new("image", x, y, anchor="nw", state="hidden"),
                "label": self._text(n.rect, n.props.get("label") or "", self.c("label"), min(24, h * 0.08))}

    def _mk_label(self, rt, n):
        x, y, w, h = n.rect
        spans = n.props["spans"]
        px = h * n.props.get("size", 0.7)
        bold = n.props.get("bold", True)
        text = "".join(s for s, _ in spans)
        f = self.fit(text, px, w - 4, bold)
        try:
            widths = [f.measure(s) for s, _ in spans]
        except Exception:
            widths = [len(s) * px * 0.6 for s, _ in spans]
        total = sum(widths)
        align = n.props.get("align", "left")
        cx = x + 2 if align == "left" else (x + (w - total) / 2 if align == "center" else x + w - 2 - total)
        ids = []
        for (s, c), sw in zip(spans, widths):
            ids.append(self._new("text", cx, y + h / 2, text=s, anchor="w", font=f,
                                 fill=self.c(c or n.props.get("role") or "text")))
            cx += sw
        return {"t": ids}

    def _mk_value(self, rt, n):
        x, y, w, h = n.rect
        return {"t": self._text(n.rect, "", self.c(n.props.get("role") or "text"), h * n.props.get("size", 0.6))}

    def _up_value(self, rt, n, st, it):
        self._set_fit(it, "t", st.get("text", ""), n.rect[3] * n.props.get("size", 0.6), n.rect[2] - 4)

    @staticmethod
    def _meter_rect(n):
        """The bar's track: below the label (vertical meters, as the Qt LevelMeter)"""
        x, y, w, h = n.rect
        lh = max(12, w * 0.5) if n.props.get("label") and not n.props.get("horizontal") else 0
        return x, y + lh, w, h - lh, lh

    def _mk_meter(self, rt, n):
        x, y, w, h, lh = self._meter_rect(n)
        if lh:
            lb = str(n.props["label"])
            self._new("text", x + w / 2, y - lh / 2, text=lb, fill=self.c("label"),
                      font=self.fit(lb, min(14, lh * 0.8), w, False))
        bg = self._new("rectangle", x, y, x + w, y + h, fill=self.c("track"), outline="")
        bar = self._new("rectangle", x, y + h, x + w, y + h, fill=self.c("meter_low"), outline="")
        return {"bg": bg, "bar": bar}

    def _up_meter(self, rt, n, st, it):
        x, y, w, h, _ = self._meter_rect(n)
        f = st.get("f", 0.0)
        if n.props.get("horizontal"):
            self.cv.coords(it["bar"], x, y, x + w * f, y + h)
        else:
            self.cv.coords(it["bar"], x, y + h * (1 - f), x + w, y + h)
        self.cv.itemconfigure(it["bar"], fill=self.c("meter_high") if f > 0.95 else self.c("meter_low"))
        self.updates += 1

    def _mk_plot(self, rt, n):
        x, y, w, h = n.rect
        bg = self._new("rectangle", x, y, x + w, y + h, fill=self.c("panel"), outline=self.c("panel_line"))
        hs = []
        r = max(6, 9 * rt.scale)
        for hd in n.handles:
            o = self._new("oval", 0, 0, 1, 1, fill=self.c(hd.color or "select"), outline=self.c("text"), width=1)
            t = self._new("text", 0, 0, text=hd.label or "", fill=T.text_on(hd.color or "select", self.colors),
                          font=self.font(r * 1.1, True))
            hs.append((o, t))
        return {"bg": bg, "handles": hs, "r": r}

    def _up_plot(self, rt, n, st, it):
        x, y = n.rect[:2]
        r = it["r"]
        for (o, t), h in zip(it["handles"], st.get("handles") or []):
            self.cv.coords(o, x + h["x"] - r, y + h["y"] - r, x + h["x"] + r, y + h["y"] + r)
            self.cv.coords(t, x + h["x"], y + h["y"])
            self.updates += 1

    def _mk_xy(self, rt, n):
        x, y, w, h = n.rect
        bg = self._new("rectangle", x, y, x + w, y + h, fill=self.c("panel"), outline=self.c("panel_line"))
        hl = self._new("line", 0, 0, 1, 1, fill=self.c("grid"))
        vl = self._new("line", 0, 0, 1, 1, fill=self.c("grid"))
        dot = self._new("oval", 0, 0, 1, 1, fill=self.c(self.accent(rt, n)), outline=self.c("text"))
        lb = rt.label(n)
        if lb:
            self._new("text", x + 4, y + 4, text=lb, anchor="nw", fill=self.c("label"), font=self.font(12 * rt.scale))
        return {"bg": bg, "h": hl, "v": vl, "dot": dot, "r": max(6, 10 * rt.scale)}

    def _up_xy(self, rt, n, st, it):
        x, y, w, h = n.rect
        px, py = x + w * st.get("fx", 0.5), y + h * (1 - st.get("fy", 0.5))
        r = it["r"]
        self.cv.coords(it["h"], x, py, x + w, py)
        self.cv.coords(it["v"], px, y, px, y + h)
        self.cv.coords(it["dot"], px - r, py - r, px + r, py + r)
        self.updates += 1

    def _mk_steps(self, rt, n):
        g = L.steps_geom(n.rect, len(n.rows), n.props["cols"], n.props["labels"], n.props["beat"])
        it = {"g": g, "cells": [], "fills": [], "labels": [], "lfill": [], "heads": [], "hpos": []}
        for rect, row in zip(g["labels"], n.rows) if n.props["labels"] else ():
            x, y, w, h = rect
            r = self._new("rectangle", x, y, x + w, y + h, fill=self.c("button"), outline="")
            t = self._text(rect, row.label, self.c("text_off"), min(h * 0.5, 18), bold=True)
            it["labels"].append((r, t))
            it["lfill"].append(None)
        for x, y, w, h in g["cells"]:
            it["cells"].append(self._new("rectangle", x, y, x + w, y + h, fill=self.c("track"), outline=""))
            it["fills"].append(None)
        for _ in n.rows:
            it["heads"].append(self._new("rectangle", 0, 0, 1, 1, fill=self.c("meter_low"), outline="", state="hidden"))
            it["hpos"].append(-1)
        it["sel"] = self._new("rectangle", 0, 0, 1, 1, outline=self.c("frame_active"), width=2, fill="", state="hidden")
        it["selpos"] = None
        return it

    def steps_fill(self, rt, n, st, r, c):
        """A cell's colour: on (the accent, the intensity row scaled), off (two shades by beat)"""
        on = st.get("mask", [0] * (r + 1))[r] >> c & 1
        beat = n.props["beat"]
        off = self.c("track") if not beat or (c // beat) % 2 == 0 else T.blend(self.c("track"), self.c("panel"), 0.45)
        lens = st.get("len") or []
        if r < len(lens) and c >= lens[r]:
            # outside the row's length: darker (an on step there still shows, faint)
            out = T.blend(self.c("background"), self.c("panel"), 0.5)
            return T.blend(out, self.c(self.accent(rt, n)), 0.25) if on else out
        if not on:
            return off
        a = self.c(self.accent(rt, n))
        if st.get("dim", 0) >> r & 1:
            return T.blend(off, a, 0.35)
        vel = st.get("vel") or []
        if r == st.get("irow") and c < len(vel):
            return T.blend(off, a, 0.3 + 0.7 * vel[c])
        return a

    def _up_steps(self, rt, n, st, it):
        cv = self.cv
        cols = n.props["cols"]
        cells = it["g"]["cells"]
        for i, iid in enumerate(it["cells"]):
            f = self.steps_fill(rt, n, st, *divmod(i, cols))
            if f != it["fills"][i]:
                it["fills"][i] = f
                cv.itemconfigure(iid, fill=f)
                self.updates += 1
        flash = st.get("flash", 0)
        for r, (rect, t) in enumerate(it["labels"]):
            lit = (bool(flash >> r & 1), bool(st.get("dim", 0) >> r & 1))
            if lit != it["lfill"][r]:
                it["lfill"][r] = lit
                cv.itemconfigure(rect, fill=self.c("meter_low") if lit[0] else self.c("button"))
                cv.itemconfigure(t, fill=self.c("on_text") if lit[0] else self.c("label" if lit[1] else "text_off"))
                self.updates += 1
        for r, c in enumerate(st.get("pos", [])):
            if c == it["hpos"][r]:
                continue
            it["hpos"][r] = c
            hid = it["heads"][r]
            if c < 0:
                cv.itemconfigure(hid, state="hidden")
            else:
                x, y, w, h = cells[r * cols + c]
                cv.coords(hid, x, y + h * 0.78, x + w, y + h)
                cv.itemconfigure(hid, state="normal")
            self.updates += 1
        sel = tuple(st.get("sel", (-1, -1)))
        if sel != it["selpos"]:
            it["selpos"] = sel
            if sel[0] < 0:
                cv.itemconfigure(it["sel"], state="hidden")
            else:
                x, y, w, h = cells[sel[0] * cols + sel[1]]
                cv.coords(it["sel"], x + 1, y + 1, x + w - 1, y + h - 1)
                cv.itemconfigure(it["sel"], state="normal")
            self.updates += 1


def put_rgb(photo, data, w, h):
    """RGB888 bytes into a PhotoImage (Tk: as PPM data, no PIL; the shim's stand-in: its pixels)"""
    f = getattr(photo, "_tks_put_rgb", None)
    if callable(f):
        f(data, w, h)
        return
    ppm = b"P6 %d %d 255\n" % (w, h) + bytes(data)
    photo.configure(width=w, height=h)
    try:
        # (binary data: Tk 8.6 doesn't recognize base64 PPM data, as bytes or as a string)
        photo.configure(data=ppm, format="PPM")
    except Exception:
        import base64
        photo.configure(data=base64.b64encode(ppm).decode("ascii"), format="PPM")


def _zoom(cv, src, k, dst=None):
    """src zoomed k times into dst (made when None): Tk's photo copy -zoom"""
    import tkinter
    if dst is None:
        dst = tkinter.PhotoImage(master=cv, width=src.width() * k, height=src.height() * k)
    try:
        dst.tk.call(dst, "copy", src, "-zoom", k, k)
    except Exception:
        dst = src.zoom(k, k)
    return dst


def _smooth_photo(cv, data, w, h, gw, gh, dst):
    """A smooth scale through PIL, None without PIL"""
    try:
        from PIL import Image as PImage, ImageTk
    except Exception:
        return None
    img = PImage.frombuffer("RGB", (w, h), bytes(data), "raw", "RGB", 0, 1).resize(
        (max(1, int(gw)), max(1, int(gh))), getattr(getattr(PImage, "Resampling", PImage), "BILINEAR"))
    if dst is not None and hasattr(dst, "paste") and (dst.width(), dst.height()) == img.size:
        dst.paste(img)
        return dst
    return ImageTk.PhotoImage(img, master=cv)


def make_class(decl):
    """The Tk widget class for a declaration (cached)"""
    cls = _classes.get(decl)
    if cls is not None:
        return cls
    import tkinter
    import tkinter.font as tkfont
    from zyngui import zynthian_gui_config as cfg
    from zyngui import zynthian_widget_base

    class DeclHost(zynthian_widget_base.zynthian_widget_base):
        __zw_decl__ = decl

        def __init__(self, parent):
            super().__init__(parent)
            colors = role_table(cfg)
            self.widget_canvas = tkinter.Canvas(self, bg=colors["background"], bd=0, highlightthickness=0,
                                                relief="flat", width=1, height=1)
            self.widget_canvas.grid(row=0, column=0, sticky="news")
            try:
                self.columnconfigure(0, weight=1)
                self.rowconfigure(0, weight=1)
            except Exception:
                pass
            self.view = View(self.widget_canvas, colors, getattr(cfg, "font_family", "Audiowide"),
                             lambda **kw: tkfont.Font(**kw))
            self._lock = threading.RLock()      # the runtime is entered from several threads (see _TkHost)
            self.host = _TkHost(self)
            self.rt = Instance(decl, self.host)
            self.pointer = Pointer(self.rt)
            self._events = []           # the main thread's calls waiting for the lock
            self._drain_id = None
            self.widget_canvas.bind("<ButtonPress-1>", lambda e: self._guard(self.pointer.down, e.x, e.y))
            self.widget_canvas.bind("<B1-Motion>", lambda e: self._guard(self.pointer.move, e.x, e.y))
            self.widget_canvas.bind("<ButtonRelease-1>", lambda e: self._guard(self.pointer.up, e.x, e.y))

        def _guard(self, f, *a, main="defer"):
            """f(*a) under the runtime's lock. The main thread never blocks on it: a thread holding
            it can be in a Tk call (tkinter hands those to the main thread and waits: an itemconfigure,
            zynthian's after_idle, the garbage collector deleting a Tk font), so waiting there
            deadlocked the UI. On the main thread, the lock busy: main="defer" runs f a few ms later
            (in order with the pointer events), "skip" not at all (the next refresh does it), a
            number waits that long at most (calls that answer zynthian), then skips f (None)"""
            if not _main_thread():
                self._lock.acquire()
            elif main == "defer":
                self._events.append((f, a))
                self._drain()
                return None
            elif not self._lock.acquire(timeout=main) if main != "skip" else not self._lock.acquire(False):
                if main != "skip":
                    logging.warning(f"uniwidgets {decl.__name__}: busy, {getattr(f, '__name__', f)} skipped")
                return None
            try:
                return f(*a)
            except Exception as e:
                logging.exception(f"uniwidgets {decl.__name__}: {e}")
            finally:
                self._lock.release()

        def _drain(self):
            """The main thread's calls in order: now, or (lock busy) a few ms later, none dropped"""
            self._drain_id = None
            if not self._events:
                return
            if self._lock.acquire(blocking=False):
                try:
                    while self._events:
                        f, a = self._events.pop(0)
                        try:
                            f(*a)
                        except Exception as e:
                            logging.exception(f"uniwidgets {decl.__name__}: {e}")
                finally:
                    self._lock.release()
            elif self._drain_id is None:
                self._drain_id = self.widget_canvas.after(5, self._drain)

        def on_size(self, event):
            if super().on_size(event):
                self._guard(self.rt.resize, self.width, self.height)
                return True
            return False

        def set_processor(self, processor):
            # (zynthian calls this on every page change of the processor: same one, nothing to do)
            super().set_processor(processor)
            if processor is not self.rt.processor or self.rt.root is None:
                self._guard(self.rt.set_processor, processor)

        def show(self):
            super().show()
            self._guard(self.rt.show)

        def hide(self):
            super().hide()
            self._guard(self.rt.hide)

        def get_monitors(self):
            pass            # the runtime polls the monitors only when the declaration uses them

        def _tick(self):
            if _main_thread():
                self.host.flush(self.rt)
            self.rt.tick()

        def refresh_gui(self):
            self._guard(self._tick, main="skip")     # (busy: the next one, 32 ms later)

        def zynpot_cb(self, i, dval):
            return bool(self._guard(self.rt.zynpot, i, dval, main=0.25))

        def switch(self, i, t):
            return bool(self._guard(self.rt.switch, i, t, main=0.25))

        def hide_on_select_mode(self):
            return bool(decl.hide_on_select)

        # zynthian_gui_control: False hides the controller column while shown (older zynthian
        # ignores it)
        SIDEBAR = bool(getattr(decl, "sidebar", True))

        def destroy(self):
            try:
                self.rt.release_all()
            except Exception:
                pass
            super().destroy()

    def _cuia(name):
        def f(self, params=None):
            return bool(self._guard(self.rt.cuia, name, params, main=0.25))
        f.__name__ = "cuia_" + name
        return f

    names = {"arrow_up", "arrow_down", "arrow_left", "arrow_right", "arrow_prev", "arrow_next", "back"}
    names |= {k[5:] for k in dir(decl) if k.startswith("cuia_")}
    for name in names:
        setattr(DeclHost, "cuia_" + name, _cuia(name))
    DeclHost.__name__ = DeclHost.__qualname__ = f"zynthian_widget_{decl.__name__}"
    _classes[decl] = DeclHost
    return DeclHost
