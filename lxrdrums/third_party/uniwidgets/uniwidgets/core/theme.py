# SPDX-License-Identifier: GPL-3.0-or-later
"""Colours as roles: a declaration names a role ("text", "select", ...), each backend maps it to its
theme (Qt: PortTheme from zynthian-ui's Theme; Tk: zynthian_gui_config). Colours that carry
meaning (synth panel bands, EQ bands) are zw.Color("#rrggbb"), kept in every theme.

Semantic roles say what a control means, so each theme can colour it: mute, solo, active (lit /
engaged), warning, alert, play, record, and group_1 .. group_6 (families for grouping controls,
e.g. voices or bands). host: zynthian's own buttons in a widget (Z, MIDI learn, options), one
colour that sets them apart from the plugin's controls. The state roles (STATE_ROLES) draw a switch that is off neutral (an outline
in text_off) and fill only when on: seven muted-looking red rings no longer say "all muted"."""

GROUPS = 6
ROLES = (
    "background", "panel", "panel_line", "text", "text_off", "label", "accent", "select",
    "select_text", "frame_active", "button", "button_text", "on_text", "line", "fill", "bar",
    "grid", "zero", "meter_low", "meter_high", "bypass", "track", "divider",
    "mute", "solo", "active", "warning", "alert", "play", "record", "value", "host",
) + tuple(f"group_{i}" for i in range(1, GROUPS + 1))
STATE_ROLES = ("mute", "solo", "active", "warning", "alert", "play", "record")


def off_neutral(c):
    """A switch in this role or colour is neutral while off (STATE_ROLES)"""
    return c in STATE_ROLES


class Color(str):
    """A fixed colour "#rrggbb" (contrast=True: text on it picks black or white)"""

    def __new__(cls, value, contrast=False):
        value = str(value).strip()
        if not (value.startswith("#") and len(value) in (4, 7)):
            raise ValueError(f"zw.Color needs '#rgb' or '#rrggbb', not {value!r}")
        if len(value) == 4:
            value = "#" + "".join(c * 2 for c in value[1:])
        obj = super().__new__(cls, value.lower())
        obj.contrast = contrast
        return obj

    def text_color(self):
        r, g, b = (int(self[i:i + 2], 16) for i in (1, 3, 5))
        return "#000000" if 0.299 * r + 0.587 * g + 0.114 * b > 150 else "#ffffff"


def role(name):
    """A theme role by name (checked)"""
    if name not in ROLES:
        raise ValueError(f"unknown role {name!r} (roles: {', '.join(ROLES)})")
    return name


def is_color(c):
    return isinstance(c, str) and c.startswith("#")


def check(c, what="colour"):
    """A role name or a '#rrggbb' colour, else ValueError"""
    if c is None or is_color(c) or c in ROLES:
        return c
    raise ValueError(f"{what}: {c!r} is neither a role nor a zw.Color")


def resolve(c, table, default="text"):
    """A role or colour -> '#rrggbb' through a backend's role table"""
    if c is None:
        c = default
    if is_color(c):
        return str(c)
    return table.get(c) or table.get(default) or "#ffffff"


def text_on(c, table):
    """The text colour on a fill of c (a lit button, a section band)"""
    if isinstance(c, Color) and c.contrast:
        return c.text_color()
    hexc = resolve(c, table)
    try:
        return Color(hexc).text_color()
    except ValueError:
        return table.get("on_text", "#000000")


def blend(a, b, t):
    """'#rrggbb' a..b at t (for derived shades)"""
    a, b = Color(a), Color(b)
    ca = [int(a[i:i + 2], 16) for i in (1, 3, 5)]
    cb = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(ca, cb))


# A light's brightness 0..255 (the levels FAINT 12, DIM 40, MID 96, LIT 255 of LED planes) as the
# share of its colour over the off colour: piecewise linear, so the levels stay apart on screen
LED_RAMP = ((0, 0.0), (12, 0.2), (40, 0.38), (96, 0.62), (255, 1.0))
LED_GLOW = 176          # from here up a light also glows (lit)


def led_alpha(level):
    try:
        v = max(0.0, min(255.0, float(level)))
    except (TypeError, ValueError):
        return 0.0
    if v <= 0:
        return 0.0
    for (a, fa), (b, fb) in zip(LED_RAMP, LED_RAMP[1:]):
        if v <= b:
            return round(fa + (fb - fa) * (v - a) / (b - a), 3)
    return 1.0


def luma(c):
    """'#rrggbb' -> its brightness 0..1 (to pick dark or light text on it)"""
    c = Color(c)
    r, g, b = (int(c[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return 0.3 * r + 0.59 * g + 0.11 * b
