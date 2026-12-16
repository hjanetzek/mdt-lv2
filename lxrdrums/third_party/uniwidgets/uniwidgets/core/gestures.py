# SPDX-License-Identifier: GPL-3.0-or-later
"""Raw pointer events -> the runtime's semantic calls, by hit testing the solved layout (the Tk
backend, and headless tests). Qt's QML components handle their drags locally and call the
semantic slots directly (no Python round trip per pointer move)."""

from uniwidgets.core import layout as L

HANDLE_RADIUS = 28.0        # reference pixels: how near a plot handle a touch must be


class Pointer:

    def __init__(self, rt):
        self.rt = rt
        self.node = None
        self.sub = None
        self.y0 = 0.0
        self.f0 = 0.0

    def down(self, x, y):
        rt = self.rt
        n = rt.hit(x, y)
        self.node, self.sub = n, None
        if n is None:
            return None
        nx, ny, nw, nh = n.rect
        k = n.kind
        if k == "tabbar":
            self.sub = L.hit_cell(L.tab_cells(n.rect, len(n.props["tabs"])), x, y)
            rt.press(n.id, self.sub)
        elif k == "selector":
            rt.press(n.id)
            count = len(rt.options(n))
            if count:
                g = L.selector_geom(n.rect, count, n.props.get("cols"), bool(rt.label(n)))
                rt.choose(n.id, L.hit_cell(g["cells"], x, y))
        elif k == "stepper":
            self.sub = L.stepper_part(n.rect, bool(rt.label(n)), x, y, L.stepper_orientation(n))
            rt.press(n.id, self.sub)
        elif k == "fader":
            rt.press(n.id)
            rt.set_fraction(n.id, L.fader_fraction(n.rect, y, rt.scale))
        elif k == "knob":
            rt.press(n.id)
            self.y0, self.f0 = y, rt.states.get(n.id, {}).get("f", 0.0)
        elif k == "encoder":
            rt.press(n.id)
            self.y0 = y
        elif k == "xy":
            rt.press(n.id)
            self._xy(n, x, y)
        elif k == "steps":
            g = L.steps_geom(n.rect, len(n.rows), n.props["cols"], n.props["labels"], n.props["beat"])
            # (the label column isn't a cell)
            self.sub = L.hit_cell(g["cells"], x, y) if x >= g["cells"][0][0] - 2 else None
            rt.press(n.id, self.sub)
        elif k == "plot":
            self.sub = self._nearest_handle(n, x - nx, y - ny)
            rt.press(n.id, self.sub)
            if self.sub is not None:
                rt.drag_handle(n.id, self.sub, x - nx, y - ny)
        else:
            rt.press(n.id)
        return n

    def move(self, x, y):
        n, rt = self.node, self.rt
        if n is None:
            return
        k = n.kind
        if k == "fader":
            rt.set_fraction(n.id, L.fader_fraction(n.rect, y, rt.scale))
        elif k == "knob":
            span = 150.0 * rt.scale
            rt.set_fraction(n.id, max(0.0, min(1.0, self.f0 + (self.y0 - y) / span)))
        elif k == "xy":
            self._xy(n, x, y)
        elif k == "encoder":
            step = max(1.0, n.props["detent_px"] * rt.scale)
            d = int((self.y0 - y) / step)
            if d:
                self.y0 -= d * step
                rt.turn(n.id, d)
        elif k == "plot" and self.sub is not None:
            rt.drag_handle(n.id, self.sub, x - n.rect[0], y - n.rect[1])

    def up(self, x=None, y=None):
        if self.node is not None:
            self.rt.release(self.node.id)
        self.node = None

    def _xy(self, n, x, y):
        nx, ny, nw, nh = n.rect
        self.rt.set_xy(n.id, max(0.0, min(1.0, (x - nx) / nw)), max(0.0, min(1.0, 1 - (y - ny) / nh)))

    def _nearest_handle(self, n, px, py):
        hs = self.rt.states.get(n.id, {}).get("handles") or []
        best, bd = None, (HANDLE_RADIUS * self.rt.scale) ** 2
        for i, h in enumerate(hs):
            d = (h["x"] - px) ** 2 + (h["y"] - py) ** 2
            if d <= bd:
                best, bd = i, d
        return best
