#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Hannes Janetzek
"""Downloaded LXR-02 / OpenElixir-02 packs as eDrumSynth LV2 preset bundles.

  lxrpack2lv2.py [--out DIR] [--name NAME] [--project] [--list] [-v]
                 [--install HOST[:PATH] [--dry-run]] [--ports PORTS_JSON]
                 PACK...

PACK: a .zip file or a folder as downloaded (e.g. a vendor's kit pack, the
factory SD card image). The project folders inside (folders holding
NN-*.PAT, NN-*.SND or NN-*.SNG, any case, at any depth) are found; macOS
copies (__MACOSX, AppleDouble "._*" files), hidden files, the LXR's TMP
folders and every other file are ignored.

Each pack becomes one bundle, DIR/eDrumSynth-<pack>.presets.lv2 (the pack's
file or folder name, or --name, reduced to letters, digits, - and _), with
one bank (pset:Bank) per project, labelled with the project's name (PRJ.NFO,
else its folder):

- a project with patterns (at least one pattern with steps): one preset per
  pattern with steps, as the LXR and MDT list them ("01 NAME"), each
  self-contained: its state is the whole project, as tools/lxr2preset.py
  writes it, starting on that pattern; the port values are the kit it
  starts with (the pattern's kit with kit autoload, else the project's
  first) and the sequencer panel's saved settings (Host mode: Zynthian's
  transport starts it, the project's tempo for Internal mode, kit autoload
  as the project's pattern change mode). Any of them loads the project.
  With --project only one preset per project instead (starting on its
  first pattern with steps).
- a project without steps (a kit pack): one preset per kit, as
  tools/snd2lv2.py maps them (placeholder kits such as "Initkit" or
  "EMPTY" left out).

Zip files are untrusted downloads: members are read, never extracted as
named. Only regular files with LXR file names are read (at most 64 KiB
each, 64 MiB and 20000 files per pack); members with absolute paths,
"..", drive letters, symlinks or encryption are skipped and reported. The
files are staged in a temporary folder (removed afterwards); nothing is
executed.

--list shows the packs' projects and the presets they give, writing
nothing. -v also says what isn't converted (macOS copies, TMP folders,
placeholder kits, patterns without steps, other files).

--install HOST[:PATH] copies the bundles to a Zynthian with rsync (else
scp): PATH defaults to upstream Zynthian's presets folder
/zynthian/zynthian-my-data/presets/lv2; nura's is
/home/jeff/.local/share/zynthian/my-data/presets/lv2 (pass it as
HOST:PATH). Then refresh the presets on the Zynthian (webconf, or restart
the UI). --dry-run prints the commands instead.

Python 3, no dependencies; shares tools/edsbundle.py (the project chunk,
the preset bundle), tools/snd2lv2.py (the kit mapping) and
tools/lxrformat.py.
"""
import argparse
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile

sys.dont_write_bytecode = True     # no __pycache__ next to the tools
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import lxrformat as lxr  # noqa: E402
import snd2lv2  # noqa: E402
from edsbundle import (Bundle, ProjectChunk, ZYNTHIAN_PRESETS, kit_order, port_values,  # noqa: E402
                       project_order, read, safe_name)

MAX_FILE = 64 * 1024            # an LXR file: a pattern is 3663 bytes, a kit 266
MAX_TOTAL = 64 * 1024 * 1024    # per pack
MAX_FILES = 20000               # per pack
LXR_FILE = re.compile(r"(?i)^(\d\d-.*\.(pat|snd|sng)|glo\.cfg|prj\.nfo)$")
PROJECT_FILE = re.compile(r"(?i)^\d\d-.*\.(pat|snd|sng)$")


class Report:
    """what was skipped, by reason (shown with -v; unsafe members always)"""

    def __init__(self, verbose):
        self.verbose = verbose
        self.skipped = {}
        self.unsafe = []

    def skip(self, reason, what):
        self.skipped.setdefault(reason, []).append(what)

    def warn(self, text):
        if self.verbose:
            print(text, file=sys.stderr)

    def print(self, pack):
        for name in self.unsafe:
            print("%s: unsafe member skipped: %r" % (pack, name), file=sys.stderr)
        if not self.verbose:
            return
        for reason, items in sorted(self.skipped.items()):
            shown = ", ".join(items[:8]) + (", ..." if len(items) > 8 else "")
            print("%s: not converted (%s): %d: %s" % (pack, reason, len(items), shown), file=sys.stderr)


# ---- staging: the pack's LXR files in a temporary folder ----

def safe_parts(name):
    """the components of a member's path, or None if it isn't a safe relative path"""
    name = name.replace("\\", "/")
    if name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        return None
    parts = [p for p in name.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts) or any("\0" in p for p in parts):
        return None
    return parts


def ignored(parts):
    """the reason a (safe) path isn't read, or None"""
    for p in parts[:-1]:
        if p.upper() == "__MACOSX":
            return "macOS copy"
        if p.upper() == "TMP":
            return "TMP folder"
        if p.startswith("."):
            return "hidden"
    base = parts[-1]
    if base.startswith("._"):
        return "macOS copy"
    if base.startswith("."):
        return "hidden"
    if not LXR_FILE.match(base):
        return "not an LXR file"
    return None


class Stage:
    """a temporary folder with the pack's LXR files (sizes limited)"""

    def __init__(self, report):
        self.dir = tempfile.mkdtemp(prefix="lxrpack-")
        self.report = report
        self.files = 0
        self.bytes = 0

    def add(self, parts, data):
        if len(data) > MAX_FILE:
            self.report.skip("larger than %d KiB" % (MAX_FILE // 1024), "/".join(parts))
            return
        if self.files >= MAX_FILES or self.bytes + len(data) > MAX_TOTAL:
            self.report.skip("pack limit", "/".join(parts))
            return
        path = os.path.join(self.dir, *parts)
        # the staged path is inside the stage (safe_parts() has no "..")
        assert os.path.realpath(path).startswith(os.path.realpath(self.dir) + os.sep)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
        self.files += 1
        self.bytes += len(data)

    def cleanup(self):
        shutil.rmtree(self.dir, ignore_errors=True)


def stage_zip(path, stage):
    report = stage.report
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            if info.is_dir():
                continue
            parts = safe_parts(info.filename)
            mode = info.external_attr >> 16
            if parts is None or stat.S_ISLNK(mode):
                report.unsafe.append(info.filename)
                continue
            if info.flag_bits & 0x1:
                report.skip("encrypted", info.filename)
                continue
            why = ignored(parts)
            if why:
                report.skip(why, info.filename)
                continue
            if info.file_size > MAX_FILE:
                report.skip("larger than %d KiB" % (MAX_FILE // 1024), info.filename)
                continue
            # the header's size may lie: read at most one byte more
            with z.open(info) as f:
                data = f.read(MAX_FILE + 1)
            stage.add(parts, data)


def stage_folder(path, stage):
    report = stage.report
    for folder, dirs, files in os.walk(path, followlinks=False):
        dirs.sort()
        rel = os.path.relpath(folder, path)
        prefix = [] if rel == "." else rel.split(os.sep)
        for d in list(dirs):
            if os.path.islink(os.path.join(folder, d)):
                report.skip("symlink", "/".join(prefix + [d]))
                dirs.remove(d)
        for f in sorted(files):
            full = os.path.join(folder, f)
            parts = prefix + [f]
            st = os.lstat(full)
            if not stat.S_ISREG(st.st_mode):
                report.skip("symlink" if stat.S_ISLNK(st.st_mode) else "not a file", "/".join(parts))
                continue
            why = ignored(parts)
            if why:
                report.skip(why, "/".join(parts))
                continue
            if st.st_size > MAX_FILE:
                report.skip("larger than %d KiB" % (MAX_FILE // 1024), "/".join(parts))
                continue
            with open(full, "rb") as fh:
                stage.add(parts, fh.read(MAX_FILE + 1))


# ---- projects ----

def project_folders(root):
    """the folders holding LXR project files, sorted"""
    found = []
    for folder, dirs, files in os.walk(root):
        dirs.sort()
        if any(PROJECT_FILE.match(f) for f in files):
            found.append(folder)
    return sorted(found)


class PackProject:
    """a project of a pack and the presets it gives"""

    def __init__(self, m, folder, root, report):
        self.folder = folder
        self.rel = os.path.relpath(folder, root)
        self.report = report

        def warn(text):
            report.warn("%s: %s" % (self.rel, text))

        self.pc = ProjectChunk(m, folder, warn)
        self.name = self.pc.project.name.strip() or os.path.basename(folder)
        self.steps = [nr for nr in sorted(self.pc.patterns) if self.pc.has_steps(nr)]
        empty = [nr for nr in sorted(self.pc.patterns) if nr not in self.steps]
        if empty and self.steps:
            report.skip("patterns without steps (no pattern preset)", "%s: %d" % (self.rel, len(empty)))
        self.kits = []
        if not self.steps:
            # as snd2lv2.read_kit(): the kit file's parameters and engines
            # (ProjectChunk read them as the plugin does), its label "NN NAME"
            for nr, (name, params, engines) in sorted(self.pc.kits.items()):
                file_name = os.path.basename(self.pc.project.files["SND"][nr])
                label = name.split(b"\0")[0].decode("latin1").strip()
                if snd2lv2.is_placeholder(file_name, label):
                    report.skip("placeholder kit", "%s/%s" % (self.rel, file_name))
                    continue

                def kit_warn(text, file_name=file_name):
                    warn("%s: %s" % (file_name, text))

                values = snd2lv2.kit_values(m, params, engines, kit_warn)
                label = label or re.sub(r"^\d\d-", "", os.path.splitext(file_name)[0])
                self.kits.append(("%02d %s" % (nr, label), values))

    def kind(self):
        return "project" if self.steps else "kits"


def unique(label, used, fmt="%s (%d)"):
    out, n = label, 2
    while out in used:
        out, n = fmt % (label, n), n + 1
    used.add(out)
    return out


def pattern_preset_label(pc, nr):
    """"01 NAME" (the pattern's number as in its file name NN-NAME.PAT; an
    unnamed pattern is named after its kit)"""
    path = pc.project.files["PAT"].get(nr)
    name = re.sub(r"\s+", " ", lxr.name8(read(path)) if path else "").strip()
    if name.upper() in ("", "LXR"):     # unnamed (the LXR's default name): the pattern's kit's name
        kit = pc.kits.get(pc.pattern_kit(nr))
        name = kit_name(kit[0]) if kit else ""
    return "%02d %s" % (nr, name) if name else "Pattern %02d" % nr


def kit_name(raw):
    name = raw.decode("latin-1", "replace") if isinstance(raw, (bytes, bytearray)) else str(raw)
    return re.sub(r"\s+", " ", name.replace("\0", " ")).strip()


def convert_pack(m, projects, out, project_only=False):
    """writes the bundle; returns [(bank label, [preset labels])]"""
    bundle = Bundle(m, out, "lxrpack2lv2.py")
    used, summary = set(), []
    for b, pp in enumerate(projects, 1):
        label = unique(pp.name, used)
        bank = bundle.bank(label)
        presets = []

        def warn(text, pp=pp):
            pp.report.warn("%s: %s" % (pp.rel, text))

        if pp.steps and project_only:
            start = pp.steps[0]
            chunk = pp.pc.chunk(start, 0, False)
            values = port_values(m, pp.pc, start, 0, False, warn)
            bundle.preset(bank, label, values, project_order(m), chunk,
                          "generated by lxrpack2lv2.py: an LXR project (its patterns, kits, songs) as eDrumSynth's state",
                          "%02d %s" % (b, label))
            presets.append(label)
        elif pp.steps:
            labels = set()
            for nr in pp.steps:
                pl = unique(pattern_preset_label(pp.pc, nr), labels)
                chunk = pp.pc.chunk(nr, 0, False)
                values = port_values(m, pp.pc, nr, 0, False, warn)
                bundle.preset(bank, pl, values, project_order(m), chunk,
                              "generated by lxrpack2lv2.py: a pattern of the LXR project %s; the state is the whole "
                              "project (its patterns, kits, songs), starting on this pattern" % label,
                              "%02d %s" % (b, pl))
                presets.append(pl)
        else:
            for kit_label, values in pp.kits:
                bundle.preset(bank, kit_label, values, kit_order(m), None, "generated by lxrpack2lv2.py: an LXR kit",
                              "%02d %s" % (b, kit_label))
                presets.append(kit_label)
        summary.append((label, presets))
    bundle.write()
    return summary


def pack_name(path):
    base = os.path.basename(os.path.normpath(path))
    if base.lower().endswith(".zip"):
        base = base[:-4]
    return base


def bundle_size(path):
    return sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(path) for f in fs)


def install(bundles, target, dry_run):
    """copies the bundles to HOST[:PATH] (rsync, else scp)"""
    host, _, path = target.partition(":")
    if not host or host.startswith("-") or any(c.isspace() for c in host):
        sys.exit("lxrpack2lv2: --install %r: HOST[:PATH]" % target)
    path = path or ZYNTHIAN_PRESETS
    if path.startswith("-"):
        sys.exit("lxrpack2lv2: --install %r: a path" % target)
    dest = "%s:%s/" % (host, path.rstrip("/"))
    if shutil.which("rsync"):
        cmd = ["rsync", "-r", "--chmod=Du=rwx,Dgo=rx,Fu=rw,Fgo=r", "--"] + [b.rstrip("/") for b in bundles] + [dest]
    else:
        cmd = ["scp", "-r", "--"] + bundles + [dest]
    print(" ".join(cmd))
    if not dry_run:
        subprocess.run(cmd, check=True)
    return cmd


def run(argv=None):
    ap = argparse.ArgumentParser(description="downloaded LXR packs (.zip or folders) as eDrumSynth preset bundles")
    ap.add_argument("packs", nargs="+", metavar="PACK", help="a pack: a .zip file or a folder")
    ap.add_argument("--out", default=".", help="where the bundles go (default: here)")
    ap.add_argument("--name", help="the bundle's name (one pack only)")
    ap.add_argument("--project", action="store_true",
                    help="one preset per project (default: one self-contained preset per pattern with steps)")
    ap.add_argument("--list", action="store_true", help="show what's found, write nothing")
    ap.add_argument("--install", metavar="HOST[:PATH]",
                    help="copy the bundles to a Zynthian (PATH default %s)" % ZYNTHIAN_PRESETS)
    ap.add_argument("--dry-run", action="store_true", help="--install: print the commands only")
    ap.add_argument("--ports", default=os.path.join(HERE, "edrumsynth_ports.json"), help="the port map")
    ap.add_argument("-v", "--verbose", action="store_true", help="also what isn't converted")
    args = ap.parse_args(argv)
    if args.name and len(args.packs) > 1:
        ap.error("--name with one pack only")
    m = snd2lv2.load_ports(args.ports)
    if "project" not in m or "panel_ports" not in m:
        sys.exit("lxrpack2lv2: %s is older than eDrumSynth 0.3.0 (no sequencer)" % args.ports)

    results, used = [], set()
    for pack in args.packs:
        report = Report(args.verbose)
        stage = Stage(report)
        try:
            if os.path.isdir(pack):
                stage_folder(pack, stage)
            elif zipfile.is_zipfile(pack):
                stage_zip(pack, stage)
            else:
                sys.exit("lxrpack2lv2: %s: not a folder or a zip file" % pack)
            projects = []
            for folder in project_folders(stage.dir):
                try:
                    projects.append(PackProject(m, folder, stage.dir, report))
                except lxr.FormatError as e:
                    report.skip("not a project", "%s (%s)" % (os.path.relpath(folder, stage.dir), e))
            name = unique(safe_name(args.name or pack_name(pack)), used, "%s-%d")
            out = os.path.join(args.out, "eDrumSynth-%s.presets.lv2" % name)
            if args.list:
                print("%s -> %s" % (pack, out))
                for pp in projects:
                    if pp.steps:
                        what = "%d patterns with steps: %s" % (
                            len(pp.steps), "1 project preset" if args.project else "%d pattern presets" % len(pp.steps))
                    else:
                        what = "no steps: %d kit presets" % len(pp.kits)
                    print("  %-12s %s (%d patterns, %d kits, %d songs, %d bpm): %s"
                          % (pp.name, pp.rel, len(pp.pc.patterns), len(pp.pc.kits), len(pp.pc.songs), pp.pc.bpm(),
                             what))
                if not projects:
                    print("  no LXR projects")
            elif projects:
                if os.path.exists(out):
                    shutil.rmtree(out)
                summary = convert_pack(m, projects, out, args.project)
                count = sum(len(p) for _, p in summary)
                print("%s: %d presets in %d banks (%d KB)" % (out, count, len(summary), bundle_size(out) // 1024))
                results.append((pack, out, summary))
            else:
                print("%s: no LXR projects" % pack, file=sys.stderr)
            report.print(pack)
        finally:
            stage.cleanup()
    if args.install and not args.list and results:
        install([out for _, out, _ in results], args.install, args.dry_run)
    return results


def main(argv=None):
    try:
        run(argv)
    except (OSError, zipfile.BadZipFile, lxr.FormatError) as e:
        sys.exit("lxrpack2lv2: %s" % e)


if __name__ == "__main__":
    main()
