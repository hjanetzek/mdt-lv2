# SPDX-License-Identifier: GPL-3.0-or-later
"""Controller helpers: kinds, ranges, enum values, value text, writes. A zctrl is zynthian's
zynthian_controller (or a fake with the same attributes); everything here tolerates missing
attributes, a missing controller is None."""

import math

SELECT_MAX = 4          # enums with up to this many options: segments; more: a stepped fader


def clamp(v, lo, hi):
    return lo if v < lo else (hi if v > hi else v)


def limits(z):
    try:
        lo, hi = float(z.value_min), float(z.value_max)
        if hi > lo:
            return lo, hi
    except (AttributeError, TypeError, ValueError):
        pass
    return 0.0, 1.0


def value(z, default=0.0):
    try:
        v = float(z.value)
        return v if math.isfinite(v) else default
    except (AttributeError, TypeError, ValueError):
        return default


def labels(z):
    lb = getattr(z, "labels", None)
    return [str(x) for x in lb] if lb else []


def is_toggle(z):
    return bool(getattr(z, "is_toggle", False))


def kind(z):
    """The component zw.auto picks: toggle / selector / stepped fader / fader.
    zynthian makes every two-label enum a toggle; named options (not off/on) stay segments."""
    lb = labels(z)
    if is_toggle(z):
        named = len(lb) == 2 and [x.lower() for x in lb] not in (["off", "on"], ["0", "1"])
        return "selector" if named else "toggle"
    if len(lb) > 1:
        return "selector" if len(lb) <= SELECT_MAX else "step"
    return "fader"


def choice_values(z, values=None):
    if values is not None:
        return [float(v) for v in values]
    ticks = getattr(z, "ticks", None)
    lb = labels(z)
    if ticks and len(ticks) == len(lb):
        return [float(t) for t in ticks]
    lo, hi = limits(z)
    return [float(v) for v in range(int(lo), int(hi) + 1)] or [0.0]


def nearest(values, v):
    return min(range(len(values)), key=lambda n: abs(values[n] - v)) if values else -1


def is_log(z):
    return bool(getattr(z, "is_logarithmic", False))


def to_fraction(z, v):
    """A value's position 0..1 on the controller's travel: linear, or for a logarithmic
    controller zynthian's own taper (its control screen, XY pad, nudge, MIDI CC):
    f = log10(1 + 9 (v - lo) / (hi - lo))"""
    lo, hi = limits(z)
    x = clamp((float(v) - lo) / (hi - lo), 0.0, 1.0)
    return math.log10(1.0 + 9.0 * x) if is_log(z) else x


def fraction(z):
    return to_fraction(z, value(z, limits(z)[0]))


def text(z, fmt=None):
    if z is None:
        return "N/A"
    v = value(z)
    if fmt is not None:
        try:
            return str(fmt(v, z))
        except Exception:
            pass
    f = getattr(z, "get_value2label", None)
    if callable(f):
        try:
            s = f()
            if s is not None:
                s = str(s)
                unit = getattr(z, "unit", None)
                if unit and isinstance(unit, str) and unit not in s and len(s) < 8:
                    s = f"{s} {unit}"
                return s
        except Exception:
            pass
    return f"{v:.2f}"


def from_fraction(z, f, steps=None):
    lo, hi = limits(z)
    f = clamp(float(f), 0.0, 1.0)
    if is_log(z):
        f = (10.0 ** f - 1.0) / 9.0
    v = lo + f * (hi - lo)
    if steps:
        v = steps[nearest(steps, v)]
    elif getattr(z, "is_integer", False):
        v = round(v)
    return v


def step_value(z, d, step=None, wrap=False):
    """The value d steps (+/-) from the controller's: through its enum values (labels), else by
    step (default: 1 for an integer controller, 1/100 of the range otherwise); at the ends it
    clamps, or wraps around (wrap)"""
    lo, hi = limits(z)
    cur = value(z, lo)
    d = int(d)
    if len(labels(z)) > 1 and step is None:
        vals = choice_values(z)
        i = nearest(vals, cur) + d
        n = len(vals)
        return vals[i % n] if wrap else vals[int(clamp(i, 0, n - 1))]
    inc = float(step) if step else (1.0 if getattr(z, "is_integer", False) else (hi - lo) / 100)
    v = cur + d * inc
    if wrap and (v > hi + 1e-9 or v < lo - 1e-9):
        span = hi - lo + (inc if getattr(z, "is_integer", False) or step else 0.0)
        v = lo + (v - lo) % span if span > 0 else lo
    v = clamp(v, lo, hi)
    if getattr(z, "is_integer", False):
        v = float(round(v))
    return v


def write(z, v):
    """Set the controller if the value differs"""
    if z is None:
        return False
    lo, hi = limits(z)
    if abs(value(z, lo - 1) - float(v)) <= (hi - lo) / 100000:
        return False
    z.set_value(v)
    return True


def reset(z):
    if z is None:
        return
    f = getattr(z, "reset_value", None)
    if callable(f):
        f()
    else:
        write(z, getattr(z, "value_default", limits(z)[0]))


def percent(v, z):
    """A fmt=: the position in the range as %"""
    lo, hi = limits(z)
    return "%d%%" % round(clamp((v - lo) / (hi - lo), 0, 1) * 100)


def fixed(digits=2, signed=False):
    """A fmt=: the value with digits decimals"""
    f = ("%+." if signed else "%.") + str(int(digits)) + "f"
    return lambda v, z: f % v
