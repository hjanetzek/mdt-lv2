# SPDX-License-Identifier: GPL-3.0-or-later
"""uniwidgets (import uniwidgets as zw): one widget declaration for zynthian's Tk and Qt UIs.

A widget file derives zw.Widget, returns a node tree from build() and exports the class with
zw.export; it imports nothing but uniwidgets. The host UI picks the backend: uniwidgets.tk
(Tk canvas items) or uniwidgets.qt (QML). The shim for legacy Tk widgets is uniwidgets.shim.
See README.md and docs/."""

__version__ = "0.2.1"

from uniwidgets.core.theme import ROLES, Color, role, led_alpha  # noqa: E402,F401
from uniwidgets.core.nodes import (  # noqa: E402,F401
    Row, Column, Grid, Stack, Spacer, Section, Fader, Knob, Selector, Stepper, Toggle, Value, Button, Pad, Pads,
    TabBar, NativeButton, LearnButton, OptionsButton, Header, Label, Meter, Axis, LogAxis, Handle, Plot, XY, Canvas, Steps, StepRow, auto,
    Free, Place, Image, Momentary, Led, Encoder)
from uniwidgets.core.widget import (  # noqa: E402,F401
    API, Widget, state, Nav, on_set, on_change, on_state, on_monitor, reset, select, pulse, export,
    declaration)
from uniwidgets.core.binding import percent, fixed  # noqa: E402,F401
from uniwidgets.core.bundle import plugin_file, sample_rate, set_sample_rate, set_file_resolver  # noqa: E402,F401
from uniwidgets.core.models import ModelWidget, load_models, parse_models, short_label, wrap_text  # noqa: E402,F401
