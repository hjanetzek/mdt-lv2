# SPDX-License-Identifier: GPL-3.0-or-later
"""Files in a plugin's own bundle (zw.plugin_file): data a widget reads at runtime, such as the
models.json of AMYX's macro_osc. The bundle comes from zynthian's lilv world when the host has
loaded it (never built here: that takes seconds), else <dir>/<bundle> on the LV2 path."""

import os
import sys
import urllib.parse

def uses_library(text):
    """True if a module's source imports the library"""
    return "uniwidgets" in text


LV2_DIRS = ("~/.lv2", "~/.local/lib/lv2", "/usr/local/lib/lv2", "/usr/lib/lv2", "/usr/lib/x86_64-linux-gnu/lv2",
            "/usr/lib/aarch64-linux-gnu/lv2", "/zynthian/zynthian-plugins/lv2")


def lilv_bundle(uri):
    """The plugin's bundle directory from zynthian's lilv world, if one is loaded, else None"""
    m = sys.modules.get("zyngine.zynthian_lv2")
    world = (getattr(m, "_world", None) or m.__dict__.get("world")) if m else None
    if world is None or not uri:
        return None
    try:
        plugin = world.get_all_plugins().get_by_uri(world.new_uri(uri))
        if plugin is None:
            return None
        return urllib.parse.unquote(urllib.parse.urlparse(str(plugin.get_bundle_uri())).path)
    except Exception:
        return None


def lv2_dirs():
    """LV2_PATH, then the usual directories"""
    paths = [p for p in os.environ.get("LV2_PATH", "").split(os.pathsep) if p] + list(LV2_DIRS)
    out = []
    for p in paths:
        p = os.path.expanduser(p)
        if p not in out:
            out.append(p)
    return out


_resolver = None


def set_file_resolver(f):
    """A process-wide resolver tried first by plugin_file: f(uri, name) -> path or None (e.g. a
    board app's own models.json for a plugin without an LV2 path). None removes it. A widget asks
    its instance first (Widget.plugin_file: the standalone ParamModel), then this"""
    global _resolver
    _resolver = f


def plugin_file(uri, name, bundle=None):
    """The path of file name in the bundle of the plugin with this URI, or None: the resolver set
    with set_file_resolver, else zynthian's lilv world, else <dir>/<bundle> on the LV2 path (bundle:
    the bundle's directory name, default the URI's last path element + ".lv2")"""
    if _resolver is not None:
        try:
            r = _resolver(uri, name)
        except Exception:
            r = None
        if r and os.path.isfile(r):
            return r
    dirs = [lilv_bundle(uri)]
    bundle = bundle or (uri.rstrip("/").rsplit("/", 1)[-1].split("#")[0] + ".lv2" if uri else None)
    if bundle:
        dirs += [os.path.join(d, bundle) for d in lv2_dirs()]
    for d in dirs:
        if d and os.path.isfile(os.path.join(d, name)):
            return os.path.join(d, name)
    return None


_rate = None
_set_rate = None


def set_sample_rate(rate):
    """A process-wide sample rate (a standalone app's default; None removes it). A widget asks its
    instance first (Widget.sample_rate: the standalone ParamModel), then this, then zynthian's JACK"""
    global _set_rate
    _set_rate = float(rate) if rate else None


def sample_rate(default=48000.0):
    """The audio sample rate the plugins run at: the one set with set_sample_rate, else JACK's from
    zynthian (zynautoconnect) when the widget runs inside zynthian (cached once known), else
    default (tests, headless)"""
    global _rate
    if _set_rate:
        return _set_rate
    if _rate:
        return _rate
    ac = sys.modules.get("zynautoconnect")
    try:
        r = float(ac.get_jackd_samplerate()) if ac is not None else 0.0
    except Exception:
        r = 0.0
    if r > 0:
        _rate = r
        return r
    return float(default)


def parse_manifest(text):
    """A zyngui:widget bundle's manifest.ttl, as far as the declarations need it (no RDF library):
    {"plugins": {plugin URI: [widget URIs]}, "widgets": {widget URI: {"binary", "help"}}}. Both
    forms: an extension bundle's "<plugin> ui:ui <widget> ." and a plugin's own block that lists
    ui:ui among its predicates (FM1Player ships its declaration that way)."""
    import re
    out = {"plugins": {}, "widgets": {}}
    body = re.sub(r"(?m)^\s*#.*$", "", text)
    for st in re.split(r"\s\.\s*(?:\n|$)", body):
        subj = re.match(r"\s*<([^>]+)>", st)
        if not subj:
            continue
        s = subj.group(1)
        for w in re.findall(r"\bui:ui\s+<([^>]+)>", st):
            out["plugins"].setdefault(s, []).append(w)
        if "zyngui:widget" in st:
            b = re.search(r"ui:binary\s+<([^>]+)>", st)
            h = re.search(r"zyngui:help\s+<([^>]+)>", st)
            out["widgets"][s] = {"binary": b.group(1) if b else None, "help": h.group(1) if h else None}
    return out
