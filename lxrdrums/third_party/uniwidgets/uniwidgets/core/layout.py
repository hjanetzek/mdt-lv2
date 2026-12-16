# SPDX-License-Identifier: GPL-3.0-or-later
"""The layout solver: the node tree -> a rectangle per node, in pixels of the widget's area. Both
backends place their items at these rectangles, so the layouts match. Sizes: weight= (share of
the parent), min= (pixels at the reference size REF, scaled with the area); gaps and margins are
reference pixels too. Also the components' inner geometry (a fader's travel, a selector's
cells), which the Tk backend draws and the core's hit testing uses."""

import math

REF = (590.0, 440.0)      # zynthian's V5 widget area, the size declarations are designed at

SLIDERS = {"fader", "knob", "meter", "xy", "plot", "canvas", "value"}


def scale_of(w, h):
    return max(0.25, min(w / REF[0], h / REF[1]))


def _split(total, children, s, gap):
    """Sizes along one axis by weight, at least min (scaled)"""
    n = len(children)
    avail = max(0.0, total - gap * (n - 1))
    mins = [float(c.min or 0) * s for c in children]
    weights = [max(0.0, c.weight) for c in children]
    sizes = [0.0] * n
    free = set(range(n))
    rest = avail
    while free:
        wsum = sum(weights[i] for i in free) or 1.0
        fixed = [i for i in free if rest * weights[i] / wsum < mins[i]]
        if not fixed:
            for i in free:
                sizes[i] = rest * weights[i] / wsum
            break
        for i in fixed:
            sizes[i] = mins[i]
            rest -= mins[i]
            free.discard(i)
        rest = max(0.0, rest)
    return sizes


def solve(root, w, h, margin=4):
    s = scale_of(w, h)
    m = margin * s
    _place(root, m, m, max(1.0, w - 2 * m), max(1.0, h - 2 * m), s, h)
    return s


def _inset(rect, d):
    x, y, w, h = rect
    return x + d, y + d, max(1.0, w - 2 * d), max(1.0, h - 2 * d)


def _place(node, x, y, w, h, s, ah):
    """ah: the widget area's height (a section's sliders get about half of it)"""
    node.rect = (x, y, w, h)
    k = node.kind
    ch = node.children
    if not ch:
        return
    if k == "section":
        _place_section(node, s, ah)
        return
    if k == "free":
        _place_free(node, s, ah)
        return
    if k in ("row", "column", "grid"):
        x, y, w, h = _inset(node.rect, (node.props.get("margin") or 0) * s)
    gap = (node.props.get("gap", 4) or 0) * s
    if k == "row":
        cx = x
        for c, cw in zip(ch, _split(w, ch, s, gap)):
            _place(c, cx, y, cw, h, s, ah)
            cx += cw + gap
    elif k == "grid":
        cols = node.props.get("cols", 2)
        rows = math.ceil(len(ch) / cols)
        cw = (w - gap * (cols - 1)) / cols
        rh = (h - gap * (rows - 1)) / max(1, rows)
        for i, c in enumerate(ch):
            r, col = divmod(i, cols)
            _place(c, x + col * (cw + gap), y + r * (rh + gap), cw, rh, s, ah)
    elif k == "stack":
        for c in ch:
            _place(c, x, y, w, h, s, ah)
    else:   # column (and any other container: stacked vertically)
        cy = y
        for c, chh in zip(ch, _split(h, ch, s, gap)):
            _place(c, x, cy, w, chh, s, ah)
            cy += chh + gap


def free_scale(node):
    """A Free container's pixels per reference unit and its origin (letterboxed, centred)"""
    x, y, w, h = node.rect
    rw, rh = node.props["ref_w"], node.props["ref_h"]
    k = max(1e-6, min(w / rw, h / rh))
    return k, x + (w - rw * k) / 2, y + (h - rh * k) / 2


def _place_free(node, s, ah):
    k, ox, oy = free_scale(node)
    for c in node.children:
        px, py, pw, ph = c.place
        _place(c, ox + px * k, oy + py * k, max(1.0, pw * k), max(1.0, ph * k), s, ah)


def image_geom(rect, iw, ih, smooth=None, snap=0.08):
    """Where a w x h image goes in rect: (x, y, w, h, smooth), centred with its aspect kept. An
    integer scale (nearest: pixel art stays sharp) when one is within snap of the fitting scale
    (or below it, when the fit is larger than 1); else the fitting scale, smooth unless
    smooth=False"""
    x, y, w, h = rect
    if iw <= 0 or ih <= 0:
        return x, y, 0.0, 0.0, False
    fit = min(w / iw, h / ih)
    n = math.floor(fit)
    if smooth is True:
        k, sm = fit, True
    elif n >= 1 and (fit - n) <= snap * fit:
        k, sm = float(n), False
    else:
        k, sm = fit, smooth is not False
    dw, dh = iw * k, ih * k
    return x + (w - dw) / 2, y + (h - dh) / 2, dw, dh, sm


def encoder_geom(rect, label=True, caption=True):
    """An encoder's cap (cx, cy, r) and its label / caption lines, as knob_geom"""
    x, y, w, h = rect
    lh = max(8.0, min(h * 0.16, 18.0))
    top = lh if label else 0.0
    bot = lh if caption else 0.0
    r = max(4.0, min(w, h - top - bot) / 2 - 2)
    cy = y + top + (h - top - bot) / 2
    return {"cx": x + w / 2, "cy": cy, "r": r, "label": (x, y, w, lh), "caption": (x, y + h - lh, w, lh), "lh": lh}


def band_height(h):
    return max(18.0, min(32.0, h * 0.07))


def section_body(node):
    x, y, w, h = node.rect
    b = band_height(h)
    return x, y + b + 4, w, max(1.0, h - b - 8)


# A section's switch columns (when the switches stand beside the sliders): a switch column is about SWITCH_COL slider widths wide; a switch cell
# (one segment, toggle or button) at least SWITCH_MIN_H reference pixels high where it can be
SWITCH_COL = 1.4
SWITCH_MIN_H = 34.0
# Switches go below the sliders only while the sliders keep this share of the widget area's height
# (else beside them); the sliders' share of the section body when the switches are below
SLIDER_MIN_FRACTION = 0.4
BELOW_SPLIT = 0.62


def switch_units(c):
    """A switch's height in cells: a selector one per segment row (+ its label), a horizontal
    stepper its row + label, a toggle or button one"""
    if c.kind == "selector":
        n = getattr(c, "n_opts", None) or len(c.props.get("options") or c.props.get("values") or ()) or 2
        cols = c.props.get("cols")
        rows = math.ceil(n / max(1, min(int(cols), n))) if cols else (math.ceil(n / math.ceil(n / 3)) if n > 4 else n)
        labelled = getattr(c, "labelled", c.props.get("label") != "")
        return rows + (0.6 if labelled else 0.0)
    if c.kind == "stepper":
        return 1.6
    return 1.0


def _switch_columns(switches, cols):
    """The switches split into cols columns in order, balanced by their units"""
    units = [switch_units(c) for c in switches]
    out, i, rest = [], 0, sum(units)
    for k in range(cols, 0, -1):
        if k == 1:
            out.append(switches[i:])
            break
        target, group, acc = rest / k, [], 0.0
        while i < len(switches) and len(switches) - i > k - 1 and (not group or acc + units[i] / 2 <= target):
            group.append(switches[i])
            acc += units[i]
            i += 1
        out.append(group)
        rest -= acc
    return out


def _place_section(node, s, ah):
    """A section's controls. Sliders (faders, knobs, meters, vertical steppers) side by side;
    switches (selectors, toggles, buttons, horizontal steppers) either in a band below them, when
    the sliders still get about half the widget area's height (SLIDER_MIN_FRACTION of ah), or else
    in columns beside them at the body's full height. switches="below"|"right"|"left" picks the
    placement; split: the sliders' share of the height (below) or of the width (beside); cols: the
    switch grid's columns (below) or the switch columns (beside), "row": one per switch."""
    bx, by, bw, bh = section_body(node)
    ch = node.children
    if any(c.kind in ("row", "column", "grid", "stack", "section") for c in ch):
        gap = 4 * s
        cy = by
        for c, chh in zip(ch, _split(bh, ch, s, gap)):
            _place(c, bx + 4, cy, bw - 8, chh, s, ah)
            cy += chh + gap
        return
    sliders = [c for c in ch if is_column(c)]
    switches = [c for c in ch if not is_column(c)]
    x0, gw = bx + 4, bw - 8
    gap = 4
    if not switches:
        for c, cw in zip(sliders, _split(gw, sliders, s, 0)):
            _place(c, x0, by, cw, bh, s, ah)
            x0 += cw
        return
    n = len(switches)
    cols = node.props.get("cols")
    if cols == "row":
        cols = n
    if not sliders:
        # switches only: a grid, row by row
        if not cols:
            cols = min(3, n) if bw > 260 * s else (min(2, n) if bw > 145 * s else 1)
        cols = max(1, min(int(cols), n))
        rows = math.ceil(n / cols)
        cw = (gw - (cols - 1) * gap) / cols
        chh = min(bh, (bh - (rows - 1) * gap) / rows)
        for i, c in enumerate(switches):
            r, col = divmod(i, cols)
            _place(c, x0 + col * (cw + gap), by + r * (chh + gap), cw, chh, s, ah)
        return
    split = node.props.get("split")
    place = node.props.get("switches")
    if place is None:
        below_share = 0.5 if n > 4 else BELOW_SPLIT
        place = "below" if bh * below_share >= SLIDER_MIN_FRACTION * ah else "right"
    if place == "below":
        _place_below(sliders, switches, cols, split, x0, by, gw, bh, s, ah)
        return
    if not cols:
        # one column up to four switches, more while a cell would be too short
        cols = 1 if n <= 4 else 2
        units = sum(switch_units(c) for c in switches)
        while cols < n and units / cols * SWITCH_MIN_H * s > bh:
            cols += 1
    cols = max(1, min(int(cols), n))
    if split is None:
        nsl = sum(max(0.0, c.weight) for c in sliders)
        split = nsl / (nsl + cols * SWITCH_COL)
    split = max(0.05, min(0.95, float(split)))
    sw = (gw - gap) * split
    tw = gw - gap - sw
    left = place == "left"
    sx = x0 + tw + gap if left else x0
    tx = x0 if left else x0 + sw + gap
    for c, cw in zip(sliders, _split(sw, sliders, s, 0)):
        _place(c, sx, by, cw, bh, s, ah)
        sx += cw
    cw = (tw - (cols - 1) * gap) / cols
    for col, group in enumerate(_switch_columns(switches, cols)):
        units = [switch_units(c) for c in group]
        avail = max(1.0, bh - gap * (len(group) - 1))
        cy = by
        for c, chh in zip(group, (avail * u / sum(units) for u in units)):
            _place(c, tx + col * (cw + gap), cy, cw, chh, s, ah)
            cy += chh + gap


def _place_below(sliders, switches, cols, split, x0, by, gw, bh, s, ah):
    """Sliders in a row on top (split: their share of the height), the switches in a grid below"""
    n = len(switches)
    if split is None:
        split = 0.5 if n > 4 else BELOW_SPLIT
    sh = bh * max(0.05, min(0.95, float(split)))
    x = x0
    for c, cw in zip(sliders, _split(gw, sliders, s, 0)):
        _place(c, x, by, cw, sh, s, ah)
        x += cw
    if not cols:
        cols = math.ceil(n / 2) if n > 4 else n
    cols = max(1, min(int(cols), n))
    rows = math.ceil(n / cols)
    sy = by + sh + 4
    gh = max(1.0, bh - sh - 4)
    gap = 4
    cw = (gw - (cols - 1) * gap) / cols
    chh = min(gh, (gh - (rows - 1) * gap) / rows)
    for i, c in enumerate(switches):
        r, col = divmod(i, cols)
        _place(c, x0 + col * (cw + gap), sy + r * (chh + gap), cw, chh, s, ah)


# The components' inner geometry (the QML components follow the same proportions)


# The fader's cap: one size for every fader of a widget (reference pixels, scaled with the area),
# narrowed only when a fader is narrower than the cap
FADER_CAP_W = 44.0
FADER_CAP_H = 20.0


def fader_cap(w, s=1.0):
    """The cap's (width, height) on a fader w pixels wide at the area's scale s"""
    return min(FADER_CAP_W * s, w * 0.9), FADER_CAP_H * s


def fader_geom(rect, s=1.0):
    x, y, w, h = rect
    fs = max(9.0, min(w * 0.22, h * 0.045))
    lh = fs * 1.4
    cap_w, cap = fader_cap(w, s)
    top = y + 2 + lh + cap / 2 + 2
    bottom = y + h - 2 - lh - cap / 2 - 6
    if bottom < top + 4:
        bottom = top + 4
    return {"fs": fs, "label": (x, y + 2, w, lh), "value": (x, y + h - 2 - lh, w, lh), "top": top,
            "bottom": bottom, "cap": cap, "cx": x + w / 2, "slot": max(4.0, w * 0.1),
            "cap_w": cap_w}


def fader_mark_px(g, minimum=7.0):
    """The marks' label size on a fader (fader_geom g): small (0.8 of the fader's text), at most what
    fits between the travel's end and the value text, at least the theme's minimum"""
    return max(minimum, min(g["fs"] * 0.8, (g["value"][1] - g["bottom"] - 1) / 1.3))


def fader_mark(g, f, px):
    """A scale-point mark at fraction f on a fader (fader_geom g) with its label px high: the tick
    across the slot (x0..x1 at y) and the label's box top and height (ly, lh). The label is centred
    on the slot just below the tick, where the cap rarely is (a mark at the bottom: in the gap
    above the value text), or above the tick where it would reach the value text"""
    y = g["bottom"] - max(0.0, min(1.0, f)) * (g["bottom"] - g["top"])
    half = g["slot"] * 1.6
    lh = px * 1.3
    below = y + 1 + lh <= g["value"][1]
    return {"y": y, "x0": g["cx"] - half, "x1": g["cx"] + half, "ly": y + 1 if below else y - 1 - lh, "lh": lh}


def fader_fraction(rect, py, s=1.0):
    g = fader_geom(rect, s)
    return max(0.0, min(1.0, (g["bottom"] - py) / (g["bottom"] - g["top"])))


def knob_geom(rect):
    x, y, w, h = rect
    fs = max(9.0, min(w * 0.2, h * 0.06, 16.0))
    lh = fs * 1.4
    r = max(6.0, min(w, h - 2 * lh - 4) / 2 - 3)
    return {"fs": fs, "label": (x, y + 2, w, lh), "value": (x, y + h - 2 - lh, w, lh),
            "cx": x + w / 2, "cy": y + 2 + lh + (h - 4 - 2 * lh) / 2, "r": r}


def selector_cols(n, cols=None, rect=None):
    """The segments' columns: cols, else one row in a wide cell, else a column (more: a grid)"""
    if cols:
        return max(1, min(int(cols), n or 1))
    if rect is not None and n <= 6 and rect[3] > 0 and rect[2] / rect[3] >= 2.5:
        return max(1, n)
    return math.ceil(n / math.ceil(n / 3)) if n > 4 else 1


def selector_geom(rect, n, cols=None, label=True):
    x, y, w, h = rect
    fs = max(9.0, min(16.0, h * 0.12))
    lh = fs * 1.4 if label else 0.0
    cols = selector_cols(n, cols, rect)
    rows = max(1, math.ceil(n / cols))
    gx, gy = x + 4, y + 2 + lh + 2
    gw, gh = w - 8, max(1.0, h - (2 + lh + 2) - 4)
    gap = 3
    cw = (gw - (cols - 1) * gap) / cols
    chh = min(56.0, (gh - (rows - 1) * gap) / rows)
    cells = []
    for i in range(n):
        r, c = divmod(i, cols)
        cells.append((gx + c * (cw + gap), gy + r * (chh + gap), cw, chh))
    return {"fs": fs, "label": (x, y + 2, w, lh), "cells": cells}


def tab_cells(rect, n, gap=4):
    x, y, w, h = rect
    n = max(1, n)
    cw = (w - (n - 1) * gap) / n
    return [(x + i * (cw + gap), y, cw, h) for i in range(n)]


def stepper_geom(rect, label=True, orientation="horizontal"):
    """A Stepper: the label above, then - | value | + in one row (the buttons about square); vertical:
    + / value / - in one column (the label sized like a fader's, the value takes the rest)"""
    x, y, w, h = rect
    if orientation == "vertical":
        fs = max(9.0, min(w * 0.22, h * 0.045, 16.0))
        lh = fs * 1.4 if label else 0.0
        cw = max(8.0, min(w - 6, 96.0))
        cx = x + (w - cw) / 2
        top = y + 2 + lh + 2
        avail = max(12.0, y + h - 2 - top)
        bh = max(8.0, min(64.0, cw * 0.9, avail * 0.3))
        vh = max(4.0, avail - 2 * bh - 6)
        return {"fs": fs, "label": (x, y + 2, w, lh), "inc": (cx, top, cw, bh),
                "value": (cx, top + bh + 3, cw, vh), "dec": (cx, top + bh + 3 + vh + 3, cw, bh)}
    fs = max(9.0, min(16.0, h * 0.2))
    lh = fs * 1.4 if label else 0.0
    ry = y + 2 + lh + 2
    rh = max(8.0, min(64.0, y + h - 2 - ry))
    ry = ry + max(0.0, (y + h - 2 - ry - rh) / 2)
    bw = max(8.0, min(rh * 1.1, (w - 8) * 0.32))
    vx, vw = x + 3 + bw + 3, max(4.0, w - 2 * bw - 12)
    return {"fs": fs, "label": (x, y + 2, w, lh), "dec": (x + 3, ry, bw, rh), "value": (vx, ry, vw, rh),
            "inc": (x + w - 3 - bw, ry, bw, rh)}


def stepper_part(rect, label, px, py, orientation="horizontal"):
    """0: the - button, 1: the + button, 2: the value (or the label)"""
    g = stepper_geom(rect, label, orientation)
    tx, ty = (4, 2) if orientation == "vertical" else (2, 4)    # (a little slack away from the value)
    for i, k in ((0, "dec"), (1, "inc")):
        bx, by, bw, bh = g[k]
        if bx - tx <= px <= bx + bw + tx and by - ty <= py <= by + bh + ty:
            return i
    return 2


def stepper_orientation(node):
    return node.props.get("orientation") or "horizontal"


def is_column(node):
    """Placed in a section's fader row: the sliders and vertical steppers"""
    return node.kind in SLIDERS or (node.kind == "stepper" and stepper_orientation(node) == "vertical")


def toggle_geom(rect):
    x, y, w, h = rect
    bh = max(8.0, min(h - 6, 72.0))
    return x + 3, y + (h - bh) / 2, max(4.0, w - 6), bh


def hit_cell(cells, px, py):
    for i, (x, y, w, h) in enumerate(cells):
        if x <= px <= x + w and y <= py <= y + h:
            return i
    # the nearest cell (touches between segments still count)
    best, bd = -1, None
    for i, (x, y, w, h) in enumerate(cells):
        d = (max(x - px, 0, px - x - w)) ** 2 + (max(y - py, 0, py - y - h)) ** 2
        if bd is None or d < bd:
            best, bd = i, d
    return best


def steps_geom(rect, rows, cols, labels=True, beat=4):
    """A Steps grid's geometry: {"labels": [rect per row], "cells": [rect per cell, row-major]};
    a label column at the left (labels), a wider gap every beat columns"""
    x, y, w, h = rect
    rows, cols = max(1, rows), max(1, cols)
    gap = max(1.0, min(w / cols, h / rows) * 0.1)
    bgap = gap * 2.5 if beat and beat < cols else gap
    lw = min(w * 0.12, max(24.0, h / rows * 1.6)) if labels else 0.0
    gx = x + (lw + gap if labels else 0.0)
    nbeat = (cols - 1) // beat if beat and beat < cols else 0
    cw = max(1.0, (x + w - gx - gap * (cols - 1 - nbeat) - bgap * nbeat) / cols)
    rh = max(1.0, (h - gap * (rows - 1)) / rows)
    xs, cx = [], gx
    for c in range(cols):
        xs.append(cx)
        cx += cw + (bgap if beat and (c + 1) % beat == 0 else gap)
    cells, lab = [], []
    for r in range(rows):
        ry = y + r * (rh + gap)
        lab.append((x, ry, lw, rh))
        cells.extend((xs[c], ry, cw, rh) for c in range(cols))
    return {"labels": lab, "cells": cells}
