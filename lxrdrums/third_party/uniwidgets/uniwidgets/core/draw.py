# SPDX-License-Identifier: GPL-3.0-or-later
"""The escape hatch: a backend-neutral display list (Graphics), and its diff onto a Tk-style
canvas (CanvasDiff). CanvasDiff needs only the tkinter.Canvas API (create_*, coords,
itemconfigure, delete), so it drives the real Tk canvas (the Tk backend) and the shim's
recording canvas, which the shim's painter paints with QPainter (the Qt backend). In steady
state a frame is coords / itemconfigure calls, no create_*."""


def _flat(points):
    if points and isinstance(points[0], (list, tuple)):
        return [float(v) for p in points for v in p[:2]]
    return [float(v) for v in points]


class Graphics:
    """Drawing calls in node pixels; colours are roles or zw.Color (role=, or color= to override)"""

    def __init__(self, w, h, scale=1.0, min_px=6):
        self.w, self.h, self.scale = w, h, scale
        self.min_px = min_px       # the smallest text (the theme's minimum label size)
        self.items = []

    def _add(self, op, coords, **style):
        self.items.append((op, tuple(coords), tuple(sorted((k, v) for k, v in style.items() if v is not None))))

    def line(self, x0, y0, x1, y1, role="grid", color=None, width=1, dash=None, key=None):
        self._add("line", (x0, y0, x1, y1), color=color or role, width=width, dash=tuple(dash) if dash else None)

    def polyline(self, points, role="line", color=None, width=2, smooth=False, dash=None):
        pts = _flat(points)
        if len(pts) >= 4:
            self._add("line", pts, color=color or role, width=width, smooth=bool(smooth) or None,
                      dash=tuple(dash) if dash else None)

    def polygon(self, points, role="fill", color=None, outline=None, width=1):
        pts = _flat(points)
        if len(pts) >= 6:
            self._add("polygon", pts, color=color or role, outline=outline, width=width if outline else None)

    def rect(self, x, y, w, h, role="panel", color=None, outline=None, width=1, radius=0):
        self._add("rect", (x, y, x + w, y + h), color=color or role, outline=outline,
                  width=width if outline else None, radius=radius or None)

    def bars(self, rects, role="bar", color=None):
        """[(x, y, w, h)] filled"""
        for r in rects:
            self.rect(*r, role=role, color=color)

    def arc(self, cx, cy, r, start, extent, role="accent", color=None, width=3):
        self._add("arc", (cx - r, cy - r, cx + r, cy + r), color=color or role, width=width,
                  start=float(start), extent=float(extent))

    def ellipse(self, cx, cy, rx, ry, role="select", color=None, outline=None, width=1):
        self._add("oval", (cx - rx, cy - ry, cx + rx, cy + ry), color=color or role, outline=outline,
                  width=width if outline else None)

    def text(self, x, y, s, role="label", color=None, size=0.8, anchor="center", font="text_font", bold=False):
        px = max(self.min_px, round(12 * size * self.scale))
        self._add("text", (x, y), color=color or role, text=str(s), size=px, anchor=anchor, font=font,
                  bold=bool(bold) or None)

    def image(self, path, x, y, w, h):
        self._add("image", (x, y), path=str(path), w=int(w), h=int(h))


class CanvasDiff:
    """Keeps a canvas' items equal to the last display list (by position). colors: role -> hex,
    fonts: {"font": family, "text_font": family}, images: path, w, h -> an image object"""

    def __init__(self, canvas, colors, fonts=None, tag="zwdraw", images=None):
        self.canvas = canvas
        self.colors = colors
        self.fonts = fonts or {}
        self.tag = tag
        self.images = images
        self.prev = []          # [(op, coords, style)]
        self.ids = []
        self.creates = 0
        self.updates = 0

    def color(self, c):
        if c is None:
            return ""
        if isinstance(c, str) and c.startswith("#"):
            return c
        return self.colors.get(c, "#ffffff")

    def _opts(self, op, style):
        st = dict(style)
        c = self.color(st.get("color"))
        o = {}
        if op == "line":
            o = {"fill": c, "width": st.get("width", 1)}
            if st.get("smooth"):
                o["smooth"] = True
            o["dash"] = st.get("dash") or ""
        elif op in ("polygon", "rect", "oval"):
            o = {"fill": c, "outline": self.color(st.get("outline")) if st.get("outline") else "",
                 "width": st.get("width") or 1}
        elif op == "arc":
            o = {"outline": c, "width": st.get("width", 1), "start": st.get("start", 0),
                 "extent": st.get("extent", 90), "style": "arc"}
        elif op == "text":
            fam = self.fonts.get(st.get("font", "text_font"), "")
            o = {"fill": c, "text": st.get("text", ""), "anchor": st.get("anchor", "center"),
                 "font": (fam, -int(st.get("size", 12))) + (("bold",) if st.get("bold") else ())}
        elif op == "image":
            if self.images is not None:
                o = {"image": self.images(st.get("path"), st.get("w"), st.get("h")), "anchor": "nw"}
        return o

    def _create(self, op, coords, style, ox, oy):
        cv = self.canvas
        c = self._abs(coords, ox, oy)
        o = self._opts(op, style)
        self.creates += 1
        if op == "line":
            return cv.create_line(*c, tags=self.tag, **o)
        if op == "polygon":
            return cv.create_polygon(*c, tags=self.tag, **o)
        if op == "rect":
            st = dict(style)
            if st.get("radius"):
                return cv.create_polygon(*rounded(c, st["radius"]), smooth=True, tags=self.tag, **o)
            return cv.create_rectangle(*c, tags=self.tag, **o)
        if op == "oval":
            return cv.create_oval(*c, tags=self.tag, **o)
        if op == "arc":
            return cv.create_arc(*c, tags=self.tag, **o)
        if op == "text":
            return cv.create_text(*c, tags=self.tag, **o)
        if op == "image":
            return cv.create_image(*c, tags=self.tag, **o)
        raise ValueError(op)

    @staticmethod
    def _abs(coords, ox, oy):
        return [v + (ox if i % 2 == 0 else oy) for i, v in enumerate(coords)]

    def apply(self, items, ox=0.0, oy=0.0):
        cv = self.canvas
        prev, ids = self.prev, self.ids
        n = len(items)
        keep = 0
        new_ids = []
        for i, it in enumerate(items):
            if i >= len(prev) or prev[i][0] != it[0] or (it[0] == "rect" and dict(prev[i][2]).get("radius")
                                                         != dict(it[2]).get("radius")):
                break
            op, coords, style = it
            iid = ids[i]
            if coords != prev[i][1] or (ox, oy) != getattr(self, "_origin", (0.0, 0.0)):
                c = self._abs(coords, ox, oy)
                if op == "rect" and dict(style).get("radius"):
                    c = rounded(c, dict(style)["radius"])
                cv.coords(iid, *c)
                self.updates += 1
            if style != prev[i][2]:
                cv.itemconfigure(iid, **self._opts(op, style))
                self.updates += 1
            new_ids.append(iid)
            keep = i + 1
        for iid in ids[keep:]:
            cv.delete(iid)
        for it in items[keep:n]:
            new_ids.append(self._create(it[0], it[1], it[2], ox, oy))
        self.prev = list(items)
        self.ids = new_ids
        self._origin = (ox, oy)

    def clear(self):
        for iid in self.ids:
            self.canvas.delete(iid)
        self.prev, self.ids = [], []


def rounded(c, r):
    """A rounded rectangle x0, y0, x1, y1 as polygon points (for create_polygon smooth=True)"""
    x0, y0, x1, y1 = c[:4]
    r = max(0.0, min(float(r), (x1 - x0) / 2, (y1 - y0) / 2))
    return [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1,
            x1 - r, y1, x0 + r, y1, x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
