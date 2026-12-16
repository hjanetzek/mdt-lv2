# SPDX-License-Identifier: GPL-3.0-or-later
"""Scale-point marks on faders: which values of a control get a labelled mark on its travel.

The rule (fader_marks): a Fader's marks= from the declaration wins ([(value, label)]; False: none).
Otherwise the plugin's LV2 scale points, only on a continuous control: not a toggle, not an
enumeration, not a stepped fader, and only a single point. A port with two or more points is a
selector of just those points in zynthian (zynthian_engine_jalv), so its points are already its
options. Marks outside the controller's range are dropped; the position is the binding's fraction
(binding.to_fraction: linear, or zynthian's log taper for a logarithmic controller).

Where the points come from (port_info): zynthian's zctrls don't carry a single scale point (the
jalv engine drops it), so inside zynthian they come from the LV2 port description zynthian_lv2
caches per plugin URI (plugin_ports_cache, from get_plugin_ports, filled when the engine built
its zctrls), read through sys.modules: uniwidgets imports nothing of zynthian. Elsewhere (the
standalone runner's ParamZctrl, the test harness' Zctrl) the zctrl itself has them:
scale_points [(value, label)] and is_enumeration."""

import sys

from uniwidgets.core import binding as B

EPS = 1e-6


def _zynthian_ports(processor):
    """{symbol: info} from zynthian's LV2 port description of the processor's plugin, or None"""
    url = getattr(getattr(processor, "engine", None), "plugin_url", None)
    lv2 = sys.modules.get("zyngine.zynthian_lv2")
    if not url or lv2 is None:
        return None
    try:
        ports = getattr(lv2, "plugin_ports_cache", {}).get(url)
        if ports is None:
            ports = lv2.get_plugin_ports(url)
        out = {}
        for p in ports or ():
            pts = [(float(sp["value"]), str(sp["label"])) for sp in p.get("scale_points") or ()]
            out[p["symbol"]] = {"points": sorted(pts), "toggled": bool(p.get("is_toggled")),
                                "enum": bool(p.get("is_enumeration")), "integer": bool(p.get("is_integer"))}
        return out
    except Exception:
        return None


def port_info(processor, zctrls):
    """{symbol: {"points": [(value, label)], "toggled", "enum", "integer"}} for the processor's
    controls: zynthian's LV2 port description, else what the zctrls carry (standalone, tests)"""
    info = _zynthian_ports(processor)
    if info is not None:
        return info
    info = {}
    for sym, z in (zctrls or {}).items():
        pts = getattr(z, "scale_points", None)
        if pts is None:
            continue
        info[sym] = {"points": sorted((float(v), str(lb)) for v, lb in pts), "toggled": B.is_toggle(z),
                     "enum": bool(getattr(z, "is_enumeration", False)),
                     "integer": bool(getattr(z, "is_integer", False))}
    return info


def fader_marks(node, z, info):
    """[(fraction, label)] for a Fader node on controller z; info: its port_info entry (or None)"""
    m = node.props.get("marks")
    if m is False or z is None:
        return []
    if m is None or m is True:
        if node.props.get("steps") or B.kind(z) != "fader" or not info:
            return []
        if info["toggled"] or info["enum"] or len(info["points"]) != 1:
            return []
        m = info["points"]
    lo, hi = B.limits(z)
    tol = (hi - lo) * EPS
    return [(B.to_fraction(z, v), str(lb)) for v, lb in m if lo - tol <= float(v) <= hi + tol]


def out_of_range(node, z):
    """The explicit marks= of a node outside z's range (for uw-check)"""
    m = node.props.get("marks")
    if not m or m is True or z is None:
        return []
    lo, hi = B.limits(z)
    tol = (hi - lo) * EPS
    return [(v, lb) for v, lb in m if not lo - tol <= float(v) <= hi + tol]
