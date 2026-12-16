#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# After dmtry3's zynthian-eka tools/check-bundles.py (GPL-3.0): the catalog entry, the relocated bundle with
# lilv (lv2info, the widget and help URIs, presets), the help fragment; plus eDrumSynth's archive and widget.
"""Check the packaged bundle (run after tools/package.sh; the CI runs it):

- package/Plugins/*: the screenshot exists, info.yml and the script agree (version / tag, symbol, content);
- dist/lv2/edrumsynth.lv2 copied to a directory with spaces: lv2info finds the plugin and its zyngui:widget
  UI; ui:binary and the help page are in the bundle (the help an HTML fragment with <h1> and <h2>); lilv
  resolves the help URI inside the relocated bundle; every preset of the manifest restores through lilv;
  no symlinks or __pycache__;
- dist/edrumsynth-lv2-<arch>.tar.gz holds exactly that bundle, edrumsynth.lv2/ at its top;
- the widget module imports from the relocated bundle on its private uniwidgets copy
  (lxrdrums/tests/widget_test.py).

Uses only Python's standard library, liblilv (ctypes) and lv2info (lilv-utils).
"""
import ctypes as C
import ctypes.util
from html.parser import HTMLParser
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SYMBOL = "edrumsynth"
URI = "https://github.com/hjanetzek/mdt-lv2/edrumsynth"
TAG_PREFIX = "edrumsynth-v"

lib = C.CDLL(ctypes.util.find_library('lilv-0') or 'liblilv-0.so.0')
ptr = C.c_void_p


def api(name, result, *args):
    fn = getattr(lib, name)
    fn.restype, fn.argtypes = result, list(args)
    return fn


world_new = api('lilv_world_new', ptr)
world_free = api('lilv_world_free', None, ptr)
new_uri = api('lilv_new_uri', ptr, ptr, C.c_char_p)
node_free = api('lilv_node_free', None, ptr)
load_bundle = api('lilv_world_load_bundle', None, ptr, ptr)
load_resource = api('lilv_world_load_resource', C.c_int, ptr, ptr)
world_get = api('lilv_world_get', ptr, ptr, ptr, ptr, ptr)
node_as_uri = api('lilv_node_as_uri', C.c_char_p, ptr)
new_state = api('lilv_state_new_from_world', ptr, ptr, ptr, ptr)
state_num_props = api('lilv_state_get_num_properties', C.c_uint, ptr)
state_free = api('lilv_state_free', None, ptr)
MAP = C.CFUNCTYPE(C.c_uint32, ptr, C.c_char_p)
uris = [None]


@MAP
def map_uri(handle, uri):
    if uri not in uris:
        uris.append(uri)
    return uris.index(uri)


class Map(C.Structure):
    _fields_ = [('handle', ptr), ('map', MAP)]


mapper = Map(None, map_uri)


class HelpFragment(HTMLParser):
    """Help screens supply their own document and stylesheet."""
    def __init__(self):
        super().__init__()
        self.tags = set()

    def handle_starttag(self, tag, attrs):
        assert tag not in {'html', 'head', 'body', 'script', 'style'}, tag
        self.tags.add(tag)


def arch():
    m = os.uname().machine
    return {"aarch64": "arm64", "x86_64": "x86_64"}.get(m, m)


# ---- the catalog entries ----
entries = sorted((ROOT / 'package/Plugins').iterdir())
assert entries, 'no package/Plugins/*'
for entry in entries:
    info = (entry / 'info.yml').read_text()
    script = (entry / f'{entry.name}.sh').read_text()
    icon = re.search(r'^icon: "([^"]+)"$', info, re.M)
    assert icon and (entry / icon.group(1)).is_file(), f'Missing catalog screenshot: {entry}'
    assert 'zynpackage_lib.sh' in script and 'PACKAGE_TYPE="lv2_plugin"' in script, entry
    assert script.rstrip().endswith('zynpackage_main "$@"'), entry
    symbol = re.search(r'^SYMBOL="([^"]+)"$', script, re.M).group(1)
    assert re.search(rf'^content: "zynthian-plugins/lv2/{re.escape(symbol)}\.lv2"$', info, re.M), entry
    assert re.search(rf'^PLUGIN_URI="{re.escape(URI)}"$', script, re.M), entry
    tag = re.search(r'^VERSION="([^"]*)"$', script, re.M).group(1)
    version = re.search(r'^version: "([^"]+)"$', info, re.M)
    if tag:
        assert version and tag == TAG_PREFIX + version.group(1), f'{entry}: VERSION {tag} vs version {version}'
    else:
        assert not version, f'{entry}: a version without a release tag'
print('Catalog: every package has its screenshot, version and tag agree')

dist = ROOT / 'dist'
built = dist / 'lv2' / f'{SYMBOL}.lv2'
assert built.is_dir(), f'{built}: run tools/package.sh first'

# ---- the archive: exactly the bundle ----
archive = dist / f'{SYMBOL}-lv2-{arch()}.tar.gz'
with tarfile.open(archive) as t:
    names = [m.name.rstrip('/') for m in t.getmembers()]
    assert all(n == f'{SYMBOL}.lv2' or n.startswith(f'{SYMBOL}.lv2/') for n in names), names[:5]
    assert not any(m.issym() or m.islnk() for m in t.getmembers()), archive
files = sorted(f'{SYMBOL}.lv2/' + str(p.relative_to(built)) for p in built.rglob('*'))
assert sorted(n for n in names if n != f'{SYMBOL}.lv2') == files, 'the archive differs from dist/lv2'
print(f'{archive.name}: {SYMBOL}.lv2/ at its top, {len(files)} entries = dist/lv2')

with tempfile.TemporaryDirectory(prefix='edrumsynth bundle relocation ') as tmp:
    tmp = Path(tmp)
    relocated = tmp / 'lv2'
    relocated.mkdir()
    bundle = relocated / built.name
    shutil.copytree(built, bundle)
    env = dict(os.environ, LV2_PATH=str(relocated))
    manifest = (bundle / 'manifest.ttl').read_text()
    assert re.search(rf'<{re.escape(URI)}>\s+a lv2:Plugin', manifest), 'plugin not in manifest.ttl'
    info = subprocess.check_output(['lv2info', URI], env=env, text=True, stderr=subprocess.PIPE)
    assert 'zyngui#widget' in info, info[:2000]
    assert str(bundle) in info or bundle.as_uri() in info, 'lv2info shows another bundle'
    widget = re.search(r'ui:binary <([^>]+)>', manifest).group(1)
    assert (bundle / widget).is_file(), widget
    help_page = re.search(r'zyngui:help <([^>]+)>', manifest).group(1)
    assert help_page == Path(widget).with_suffix('.html').name, help_page
    help_text = (bundle / help_page).read_text()
    parser = HelpFragment()
    parser.feed(help_text)
    parser.close()
    assert {'h1', 'h2'} <= parser.tags, 'the help page needs <h1> and <h2>'
    # lilv must resolve the help URI inside the relocated bundle, including spaces.
    world = world_new()
    bundle_uri = new_uri(world, (bundle.as_uri() + '/').encode())
    load_bundle(world, bundle_uri)
    widget_uri = new_uri(world, (URI + '#zyngui').encode())
    predicate = new_uri(world, b'http://zynthian.org/ns/lv2/zyngui#help')
    help_uri = world_get(world, widget_uri, predicate, None)
    assert help_uri and node_as_uri(help_uri).decode() == (bundle / help_page).as_uri(), 'help URI'
    for node in (help_uri, predicate, widget_uri):
        node_free(node)
    print('Widget: lv2info shows the zyngui:widget, ui:binary and help in the relocated bundle')

    # Every preset of the manifest restores through lilv (its port values, the pattern presets' state too)
    presets = re.findall(r'^<([^>]+)>\s*\n\s*a pset:Preset', manifest, re.M)
    assert len(presets) >= 11, presets
    for uri in presets:
        node = new_uri(world, uri.encode())
        load_resource(world, node)
        state = new_state(world, C.byref(mapper), node)
        assert state, uri
        state_free(state)
        node_free(node)
    node_free(bundle_uri)
    world_free(world)
    print(f'Presets: all {len(presets)} restore through lilv from the relocated bundle')

    assert not any(p.is_symlink() for p in bundle.rglob('*')), 'symlinks in the bundle'
    assert not any(p.name == '__pycache__' for p in bundle.rglob('*')), '__pycache__ in the bundle'

    # The widget module on its private uniwidgets copy, from the relocated bundle
    subprocess.run([sys.executable, '-I', str(ROOT / 'lxrdrums/tests/widget_test.py'), str(bundle),
                    str(ROOT / 'lxrdrums/third_party/uniwidgets'), str(tmp / 'widget test')],
                   check=True, stdout=subprocess.DEVNULL)
    print('Widget module: imports and builds from the relocated bundle (lxrdrums/tests/widget_test.py)')
print('check-bundles: OK')
