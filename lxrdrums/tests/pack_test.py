#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Hannes Janetzek
"""Tests of tools/lxrpack2lv2.py (run by ctest): downloaded LXR packs as
eDrumSynth preset bundles, on synthetic packs written here (no third party
data):

  pack_test.py WORKDIR [-v]

- a pack as a folder and as a zip file (with a __MACOSX copy, AppleDouble
  "._" files, .DS_Store, a TMP folder, a picture): a project with patterns
  (nested two folders deep) and a kits-only project (with placeholder kits);
  the zip gives the same bundle as the folder;
- the project preset: its state is the project chunk lxr2preset.py writes
  (edsbundle.ProjectChunk), its ports the start kit and the panel; the
  pattern presets (--per-pattern): seq_pattern and the pattern's kit, no
  state; the kits-only project: a preset per kit as snd2lv2.py maps it,
  placeholders left out;
- a malicious zip: members with "..", absolute paths, a drive letter, a
  symlink, an oversized file and a lying size header are skipped and
  reported; nothing is written outside the output folder; its legitimate
  project is converted;
- --list writes nothing; --install --dry-run (the command, never run);
  bad hosts refused.
WORKDIR keeps the folder pack's bundle (eDrumSynth-PackA.presets.lv2) and
pack.chunk, the project preset's chunk (02_myproj.ttl), for ctest's
sord_validate_pack and lilv_pack.
"""
import base64
import contextlib
import io
import os
import re
import shutil
import stat
import sys
import tempfile
import unittest
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.join(os.path.dirname(HERE), "tools")
sys.dont_write_bytecode = True
sys.path.insert(0, TOOLS)
sys.path.insert(0, HERE)
import converter_test as ct  # noqa: E402  (its synthetic projects)
import edsbundle  # noqa: E402
import lxrformat as lxr  # noqa: E402
import lxrpack2lv2  # noqa: E402
import make_factory  # noqa: E402
import snd2lv2  # noqa: E402

PORTS = ct.PORTS
WORKDIR = None


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def make_pack(root):
    """a pack folder: PackA/Projects/Demo/MYPROJ (patterns), PackA/Kits
    (kits only), TMP, __MACOSX, .DS_Store, a picture"""
    pack = os.path.join(root, "PackA")
    proj = ct.Project(os.path.join(pack, "Projects", "Demo"), "MYPROJ")
    proj.globals(128, "MyProj")
    proj.kit(0, "KITZERO", ct.kit_params(0))
    proj.kit(1, "KITONE", ct.kit_params(1), engines=[0, 0, 1, 1, 2, 3])
    proj.pattern(0, ct.Pat("EMPTY"))                       # no steps
    p1 = ct.Pat("BEAT", kit=1)
    for i in range(0, 16, 4):
        p1.hit(0, i)
    p1.hit(3, 4).hit(5, 2)
    proj.pattern(1, p1)
    p2 = ct.Pat("FILL", kit=7)                              # a kit the project hasn't
    p2.hit(3, 12, vel=90).hit(1, 14)
    proj.pattern(2, p2)
    proj.song(0, "SONG", [1, 2, 1])
    kits = ct.Project(pack, "Kits")
    kits.globals(120, "KitPack")
    kits.kit(0, "BOOM", ct.kit_params(2))
    kits.kit(1, "CLAP", ct.kit_params(3), engines=[0, 1, 1, 1, 2, 3])
    kits.kit(2, "Initkit", ct.kit_params(0))                # placeholder
    kits.kit(3, "EMPTY", ct.kit_params(0))                  # placeholder
    kits.pattern(0, ct.Pat("E"))
    # what is ignored
    write(os.path.join(pack, "TMP", "TMP.PAT"), ct.Pat("T").data())
    write(os.path.join(pack, "TMP", "05-TMPK.SND"), lxr.pack_kit("TMPK", ct.kit_params(4)))
    write(os.path.join(pack, ".DS_Store"), b"\0Bud1")
    write(os.path.join(pack, "cover.jpg"), b"\xff\xd8\xff")
    for d, _, files in list(os.walk(os.path.join(pack, "Projects"))):
        for f in files:
            rel = os.path.relpath(os.path.join(d, f), pack)
            # macOS's copy: AppleDouble files, and a full copy of a project
            write(os.path.join(pack, "__MACOSX", os.path.dirname(rel), "._" + f), b"\0\x05\x16\x07")
            with open(os.path.join(d, f), "rb") as src:
                write(os.path.join(pack, "__MACOSX", "copy", rel), src.read())
    write(os.path.join(pack, "Projects", "._00-BOGUS.SND"), b"\0\x05\x16\x07")
    return pack


def zip_folder(folder, path):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for d, dirs, files in os.walk(folder):
            dirs.sort()
            for f in sorted(files):
                full = os.path.join(d, f)
                z.write(full, os.path.join(os.path.basename(folder), os.path.relpath(full, folder)))
    return path


def presets_of(bundle):
    """{label: (file, {symbol: value}, chunk or None, bank)} and the banks {uri: label}"""
    with open(os.path.join(bundle, "manifest.ttl"), encoding="utf-8") as f:
        manifest = f.read()
    banks = dict(re.findall(r'<(manifest\.ttl#bank\d+)>\s*a pset:Bank ;\s*lv2:appliesTo <[^>]+> ;\s*rdfs:label "([^"]*)"',
                            manifest))
    out = {}
    for name in re.findall(r"rdfs:seeAlso <([^>]+)>", manifest):
        with open(os.path.join(bundle, name), encoding="utf-8") as f:
            text = f.read()
        label = re.search(r'rdfs:label "([^"]*)"', text).group(1)
        bank = re.search(r"pset:bank <([^>]+)>", text).group(1)
        values = {s: float(v) for s, v in re.findall(r'lv2:symbol "([a-z0-9_]+)" ;\s*pset:value (-?[0-9.]+)', text)}
        m = re.search(r'"([A-Za-z0-9+/=]+)"\^\^xsd:base64Binary', text)
        out[label] = (name, values, base64.b64decode(m.group(1)) if m else None, bank)
    return out, banks


def run_tool(*args):
    err, outp = io.StringIO(), io.StringIO()
    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(outp):
        result = lxrpack2lv2.run([str(a) for a in args])
    return result, outp.getvalue(), err.getvalue()


class PackTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="lxrpack-test-")
        self.pack = make_pack(self.tmp)
        self.out = os.path.join(self.tmp, "out")
        os.makedirs(self.out)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def project_dir(self):
        return os.path.join(self.pack, "Projects", "Demo", "MYPROJ")

    def check_bundle(self, bundle, per_pattern):
        presets, banks = presets_of(bundle)
        self.assertEqual(sorted(banks.values()), ["KitPack", "MyProj"])
        bank_of = {label: uri for uri, label in banks.items()}
        # the project preset: as lxr2preset.py (edsbundle) builds it
        pc = edsbundle.ProjectChunk(PORTS, self.project_dir(), lambda t: None)
        name, values, chunk, bank = presets["MyProj"]
        self.assertEqual(bank, bank_of["MyProj"])
        self.assertEqual(chunk, pc.chunk(1, 0, False))       # pattern 1: the first with steps
        expected = edsbundle.port_values(PORTS, pc, 1, 0, False, lambda t: None)
        for sym in edsbundle.project_order(PORTS):
            self.assertEqual(values[sym], round(expected[sym], 1), sym)
        self.assertEqual(values["seq_pattern"], 1)
        self.assertEqual(values["seq_mode"], 1)
        self.assertEqual(values["seq_tempo"], 128)
        # pattern presets: port values only
        pattern_presets = {k: v for k, v in presets.items() if k.startswith("MyProj: Pattern")}
        if per_pattern:
            self.assertEqual(sorted(pattern_presets), ["MyProj: Pattern 01 BEAT", "MyProj: Pattern 02 FILL"])
            _, v1, c1, b1 = pattern_presets["MyProj: Pattern 01 BEAT"]
            self.assertIsNone(c1)
            self.assertEqual(b1, bank_of["MyProj"])
            self.assertEqual(v1["seq_pattern"], 1)
            kit1 = snd2lv2.kit_values(PORTS, pc.kits[1][1], pc.kits[1][2], lambda t: None)
            for sym, val in kit1.items():
                self.assertEqual(v1[sym], round(val, 1), sym)
            _, v2, c2, _ = pattern_presets["MyProj: Pattern 02 FILL"]
            self.assertEqual(v2, {"seq_pattern": 2})             # its kit (7) isn't in the project
        else:
            self.assertEqual(pattern_presets, {})
        # the kits-only project: snd2lv2's mapping, no placeholders
        kit_presets = {k: v for k, v in presets.items() if v[3] == bank_of["KitPack"]}
        self.assertEqual(sorted(kit_presets), ["00 BOOM", "01 CLAP"])
        kits = os.path.join(self.pack, "Kits")
        for label, f in (("00 BOOM", "00-BOOM.SND"), ("01 CLAP", "01-CLAP.SND")):
            exp_label, exp = snd2lv2.read_kit(PORTS, os.path.join(kits, f), False, False)
            self.assertEqual(exp_label, label)
            _, values, chunk, _ = kit_presets[label]
            self.assertIsNone(chunk)
            self.assertEqual(values, {s: round(v, 1) for s, v in exp.items()})
        # nothing of TMP, __MACOSX
        self.assertFalse([k for k in presets if "TMP" in k])
        self.assertEqual(len(presets), 3 + (2 if per_pattern else 0))
        return presets

    def test_folder_and_zip(self):
        (r,), out, err = run_tool("--out", self.out, "--per-pattern", self.pack)
        bundle = os.path.join(self.out, "eDrumSynth-PackA.presets.lv2")
        self.assertEqual(r[1], bundle)
        self.check_bundle(bundle, True)
        # the zip (as a download: the folder inside it) gives the same bundle
        z = zip_folder(self.pack, os.path.join(self.tmp, "PackA.zip"))
        zout = os.path.join(self.tmp, "zout")
        os.makedirs(zout)
        run_tool("--out", zout, "--per-pattern", z)
        zb = os.path.join(zout, "eDrumSynth-PackA.presets.lv2")
        self.assertEqual(sorted(os.listdir(zb)), sorted(os.listdir(bundle)))
        for f in os.listdir(bundle):
            with open(os.path.join(bundle, f), "rb") as a, open(os.path.join(zb, f), "rb") as b:
                self.assertEqual(a.read(), b.read(), f)
        # for ctest's sord_validate_pack and lilv_pack
        if WORKDIR:
            dest = os.path.join(WORKDIR, "eDrumSynth-PackA.presets.lv2")
            shutil.rmtree(dest, ignore_errors=True)
            shutil.copytree(bundle, dest)
            presets, _ = presets_of(bundle)
            name, _, chunk, _ = presets["MyProj"]
            self.assertEqual(name, "02_myproj.ttl")     # bank 2: Kits sorts first
            with open(os.path.join(WORKDIR, "pack.chunk"), "wb") as f:
                f.write(chunk)

    def test_without_per_pattern_and_verbose(self):
        _, out, err = run_tool("--out", self.out, "-v", self.pack)
        self.check_bundle(os.path.join(self.out, "eDrumSynth-PackA.presets.lv2"), False)
        for reason in ("macOS copy", "TMP folder", "hidden", "not an LXR file", "placeholder kit"):
            self.assertIn("(%s)" % reason, err)

    def test_name_and_two_packs(self):
        _, out, _ = run_tool("--out", self.out, "--name", "My Pack!", self.pack)
        self.assertTrue(os.path.isdir(os.path.join(self.out, "eDrumSynth-My-Pack.presets.lv2")))
        z = zip_folder(self.pack, os.path.join(self.tmp, "PackA.zip"))
        r, _, _ = run_tool("--out", self.out, self.pack, z)
        self.assertEqual([os.path.basename(b) for _, b, _ in r],
                         ["eDrumSynth-PackA.presets.lv2", "eDrumSynth-PackA-2.presets.lv2"])
        with self.assertRaises(SystemExit):
            run_tool("--name", "x", self.pack, z)

    def test_list(self):
        _, out, _ = run_tool("--out", self.out, "--list", "--per-pattern", self.pack)
        self.assertEqual(os.listdir(self.out), [])
        self.assertIn("MyProj", out)
        self.assertIn("2 patterns with steps: 1 project preset + 2 pattern presets", out)
        self.assertIn("no steps: 2 kit presets", out)

    def test_malicious_zip(self):
        z = os.path.join(self.tmp, "evil.zip")
        good = ct.Project(os.path.join(self.tmp, "src"), "GOOD")
        good.globals(120, "Good")
        good.kit(0, "KICK", ct.kit_params(5))
        with zipfile.ZipFile(z, "w") as zf:
            for f in sorted(os.listdir(good.dir)):
                zf.write(os.path.join(good.dir, f), "pack/GOOD/" + f)
            kit = lxr.pack_kit("EVIL", ct.kit_params(6))
            for name in ("../00-EVIL.SND", "../../outside/01-EVIL.SND", "pack/../../02-EVIL.SND",
                         "/tmp/abs/03-EVIL.SND", "C:\\evil\\04-EVIL.SND", "pack\\..\\..\\05-EVIL.SND"):
                zf.writestr(name, kit)
            link = zipfile.ZipInfo("pack/GOOD/06-LINK.SND")
            link.external_attr = (stat.S_IFLNK | 0o777) << 16
            zf.writestr(link, "/etc/passwd")
            zf.writestr("pack/GOOD/07-HUGE.PAT", b"\0" * (lxrpack2lv2.MAX_FILE + 1))
        r, out, err = run_tool("--out", self.out, z)
        for name in ("../00-EVIL.SND", "/tmp/abs/03-EVIL.SND", "C:\\evil\\04-EVIL.SND", "pack/GOOD/06-LINK.SND"):
            self.assertIn("unsafe member skipped: %r" % name, err)
        presets, banks = presets_of(os.path.join(self.out, "eDrumSynth-evil.presets.lv2"))
        self.assertEqual(sorted(presets), ["00 KICK"])
        # nothing written outside the output folder (the stage is removed)
        for d in (self.tmp, os.path.dirname(self.tmp), os.path.join(self.tmp, "outside")):
            self.assertFalse([f for f in os.listdir(d) if "EVIL.SND" in f.upper()] if os.path.isdir(d) else [])
        for d, _, files in os.walk(self.tmp):
            self.assertFalse([f for f in files if "EVIL.SND" in f], d)

    def test_size_header_lies(self):
        # a member stored with a small size in its central directory but
        # inflating to more than the limit: read capped, skipped
        z = os.path.join(self.tmp, "bomb.zip")
        with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("p/GOOD/00-BOMB.PAT", b"\0" * (4 * lxrpack2lv2.MAX_FILE))
            zf.writestr("p/GOOD/01-KICK.SND", lxr.pack_kit("KICK", ct.kit_params(5)))
        with open(z, "rb") as f:
            data = bytearray(f.read())
        # patch the uncompressed size of the first member (local and central headers) to 3663
        big = (4 * lxrpack2lv2.MAX_FILE).to_bytes(4, "little")
        data = data.replace(big, (3663).to_bytes(4, "little"))
        with open(z, "wb") as f:
            f.write(data)
        stage = lxrpack2lv2.Stage(lxrpack2lv2.Report(False))
        try:
            try:
                lxrpack2lv2.stage_zip(z, stage)
            except zipfile.BadZipFile:
                pass        # zipfile notices the size: refused, fine
            for d, _, files in os.walk(stage.dir):
                for f in files:
                    self.assertLessEqual(os.path.getsize(os.path.join(d, f)), lxrpack2lv2.MAX_FILE)
        finally:
            stage.cleanup()

    def test_install_dry_run(self):
        r, out, _ = run_tool("--out", self.out, "--install", "zynthian.local", "--dry-run", self.pack)
        self.assertIn("zynthian.local:%s/" % edsbundle.ZYNTHIAN_PRESETS, out)
        r, out, _ = run_tool("--out", self.out, "--install",
                             "nura:/home/jeff/.local/share/zynthian/my-data/presets/lv2", "--dry-run", self.pack)
        self.assertIn("nura:/home/jeff/.local/share/zynthian/my-data/presets/lv2/", out)
        self.assertIn(os.path.join(self.out, "eDrumSynth-PackA.presets.lv2"), out)
        for bad in ("-oProxyCommand=x", "host:-rf", ":path"):
            with self.assertRaises(SystemExit):
                run_tool("--out", self.out, "--install", bad, "--dry-run", self.pack)

    def test_no_projects(self):
        empty = os.path.join(self.tmp, "nothing")
        os.makedirs(empty)
        write(os.path.join(empty, "readme.txt"), b"hello")
        r, out, err = run_tool("--out", self.out, empty)
        self.assertEqual(r, [])
        self.assertIn("no LXR projects", err)
        self.assertEqual(os.listdir(self.out), [])


class FactoryTest(unittest.TestCase):
    """tools/make_factory.py's styles: kits that map back to their port
    values, the sequencer's features used (the rendering: factory_test.c)"""

    def test_kits_round_trip(self):
        kits = make_factory.factory_kits(os.path.join(os.path.dirname(HERE), "edrumsynth.lv2", "presets.ttl"))
        names = PORTS["engines"]
        for style in make_factory.styles(PORTS):
            for kit in style.kits:
                values = dict(kits[kit.base])
                values.update(kit.settings)
                params, engines = make_factory.kit_from_values(PORTS, values)
                back = snd2lv2.kit_values(PORTS, params, engines, self.fail)
                for p in PORTS["ports"]:
                    if p["kit"] and (p["slot"] is None or names[engines[p["slot"]]] in p["engines"]):
                        self.assertEqual(back[p["symbol"]], values[p["symbol"]], (style.slug, p["symbol"]))

    def test_features(self):
        used = set()
        for style in make_factory.styles(PORTS):
            self.assertGreaterEqual(len(style.patterns), 2, style.slug)
            for pat in style.patterns:
                pattern = lxr.parse_pattern(pat.data())
                for t, track in enumerate(pattern.tracks):
                    for step in track:
                        if not step.active:
                            continue
                        used |= {"lock"} if any(step.locks) else set()
                        used |= {"flam"} if step.flam > 1 else set()
                        used |= {"shift"} if step.shift else set()
                        used |= {"probability"} if step.probability < 100 else set()
                        used |= {"note"} if step.note != lxr.DEFAULT_NOTE else set()
                used |= {"shuffle"} if pattern.shuffle else set()
                used |= {"lengths"} if len(set(pattern.lengths)) > 1 else set()
                used |= {"kit per pattern"} if pat.kit else set()
            used |= {"song"} if style.song else set()
        # (no flams: they didn't fit any style; the sequencer's tests cover them)
        self.assertEqual(used, {"lock", "shift", "probability", "note", "shuffle", "lengths",
                                "kit per pattern", "song"})


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    if args:
        WORKDIR = args[0]
        os.makedirs(WORKDIR, exist_ok=True)
    unittest.main(argv=[sys.argv[0]] + [a for a in sys.argv[1:] if a.startswith("-")])
