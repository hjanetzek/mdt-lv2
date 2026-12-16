#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Hannes Janetzek
"""The bundle's zynthian widget and its library (run by ctest):

  widget_test.py BUNDLE_DIR UNIWIDGETS_SRC WORK_DIR

BUNDLE_DIR: an edrumsynth.lv2 (the build tree's or an installed one);
UNIWIDGETS_SRC: third_party/uniwidgets (the unchanged copy, used here as
"an installed uniwidgets"); WORK_DIR: scratch, recreated.

Each case imports zynthian_widget_edrumsynth.py as zynthian does (by its
path, not registered in sys.modules) in a fresh `python3 -I -S` (no site
packages: no system uniwidgets), with tkinter blocked unless said:

- no uniwidgets installed: the bundle's private copy (package edrumsynth_uw,
  every module from the bundle), never a module named uniwidgets, no
  tkinter; zw.export gives its placeholder class for the declaration;
  importing the module again reuses the copy (same PIN), a bundle with
  another PIN loads its own;
- an installed uniwidgets whose API fits (0.9): that one, no private copy;
- installed with API 0.1, 1.0, or broken: the private copy;
- neither (the bundle without its copy): ImportError, which zynthian logs
  before showing the controller pages.
"""
import json
import os
import re
import shutil
import subprocess
import sys

CHILD = r'''
import importlib.abc, importlib.util, json, os, sys

bundle, extra, block_tk, mode = sys.argv[1], sys.argv[2], sys.argv[3] == "1", sys.argv[4]

class NoTk(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path=None, target=None):
        if name == "tkinter" or name.startswith("tkinter.") or name == "_tkinter":
            raise ImportError("tkinter blocked by the test")
        return None

if block_tk:
    sys.meta_path.insert(0, NoTk())
if extra:
    sys.path.insert(0, extra)

def load(b):
    path = os.path.join(b, "zynthian_widget_edrumsynth.py")
    spec = importlib.util.spec_from_file_location("zynthian_widget_edrumsynth", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

try:
    mod = load(bundle)
except ImportError as e:
    print(json.dumps({"error": str(e)}))
    sys.exit(0)
zw = mod.zw
exp = mod.zynthian_widget_edrumsynth
decl = zw.declaration(exp)
res = {
    "zw": zw.__name__,
    "zw_file": os.path.realpath(zw.__file__),
    "export": exp.__name__,
    "placeholder": hasattr(exp, "__zw_decl__") and not hasattr(exp, "zyngui_control"),
    "decl": decl.__name__ if decl else None,
    "decl_is_widget": bool(decl) and issubclass(decl, zw.Widget),
    "multi_instance": getattr(mod, "MULTI_INSTANCE", None),
    "tkinter": any(n == "tkinter" or n.startswith("tkinter.") for n in sys.modules),
    "uniwidgets_loaded": any(n == "uniwidgets" or n.startswith("uniwidgets.") for n in sys.modules),
    "private": sorted(n for n in sys.modules if n == "edrumsynth_uw" or n.startswith("edrumsynth_uw.")),
    "private_files": sorted({os.path.realpath(getattr(m, "__file__", "") or "")
                             for n, m in sys.modules.items() if n.startswith("edrumsynth_uw")}),
}
if mode == "reload":
    again = load(bundle)
    res["reused"] = again.zw is zw
elif mode.startswith("other:"):
    other = load(mode[6:])
    res["other_zw_file"] = os.path.realpath(other.zw.__file__)
    res["other_is_new"] = other.zw is not zw
print(json.dumps(res))
'''


def run_child(work, bundle, extra="", block_tk=True, mode=""):
    child = os.path.join(work, "child.py")
    with open(child, "w") as f:
        f.write(CHILD)
    out = subprocess.run([sys.executable, "-I", "-S", "-B", child, bundle, extra, "1" if block_tk else "0", mode],
                         capture_output=True, text=True, cwd=work)
    if out.returncode != 0:
        raise SystemExit(f"child failed ({mode}):\n{out.stderr}")
    return json.loads(out.stdout.strip().splitlines()[-1])


failures = []


def check(name, cond, info=None):
    print(("ok   " if cond else "FAIL ") + name)
    if not cond:
        failures.append(name)
        if info is not None:
            print("     " + json.dumps(info, indent=1)[:2000])


def installed_copy(src, dest, api=None, broken=False):
    """dest/uniwidgets: the unchanged copy, its API set to api, or broken"""
    shutil.copytree(os.path.join(src, "uniwidgets"), os.path.join(dest, "uniwidgets"))
    if api is not None:
        w = os.path.join(dest, "uniwidgets", "core", "widget.py")
        text = open(w).read()
        text, n = re.subn(r"^API = \([^)]*\)", "API = (%d, %d)" % api, text, count=1, flags=re.M)
        assert n == 1, "no API line in core/widget.py"
        open(w, "w").write(text)
    if broken:
        with open(os.path.join(dest, "uniwidgets", "__init__.py"), "a") as f:
            f.write("\nraise RuntimeError('a broken uniwidgets')\n")
    return dest


def main():
    if len(sys.argv) != 4:
        raise SystemExit(__doc__)
    bundle, src, work = (os.path.realpath(a) for a in sys.argv[1:])
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work)
    priv_dir = os.path.join(bundle, "edrumsynth_uw")
    for f in ("zynthian_widget_edrumsynth.py", "zynthian_widget_edrumsynth.html", "edrumsynth_uw/__init__.py",
              "edrumsynth_uw/tk/__init__.py", "edrumsynth_uw/LICENSE", "edrumsynth_uw/PIN"):
        check(f"bundle has {f}", os.path.isfile(os.path.join(bundle, f)))
    pin = open(os.path.join(src, "PIN")).read().strip()
    check("the private copy's PIN is third_party's", open(os.path.join(priv_dir, "PIN")).read().strip() == pin)
    # the private copy: only the imports renamed
    for root, _, files in os.walk(os.path.join(src, "uniwidgets")):
        for f in files:
            if not f.endswith(".py"):
                continue
            rel = os.path.relpath(os.path.join(root, f), os.path.join(src, "uniwidgets"))
            a = open(os.path.join(root, f)).read()
            b = open(os.path.join(priv_dir, rel)).read()
            expect = re.sub(r"(?m)^(\s*)from uniwidgets([. ])", r"\1from edrumsynth_uw\2", a)
            expect = re.sub(r"(?m)^(\s*)import uniwidgets([. \n])", r"\1import edrumsynth_uw\2", expect)
            check(f"edrumsynth_uw/{rel} = uniwidgets/{rel}, imports renamed", b == expect)
            check(f"edrumsynth_uw/{rel} imports no uniwidgets",
                  not re.search(r"(?m)^\s*(from|import) uniwidgets\b", b))

    r = run_child(work, bundle, mode="reload")
    check("no uniwidgets: the private copy", r.get("zw") == "edrumsynth_uw", r)
    check("no uniwidgets: every private module from the bundle",
          r.get("private") and all(p.startswith(priv_dir + os.sep) for p in r["private_files"]), r)
    check("no uniwidgets: no module named uniwidgets", r.get("uniwidgets_loaded") is False, r)
    check("no uniwidgets: no tkinter", r.get("tkinter") is False, r)
    check("zw.export: the placeholder class", r.get("export") == "zynthian_widget_EDrumSynth"
          and r.get("placeholder") is True, r)
    check("the declaration: EDrumSynth, a zw.Widget", r.get("decl") == "EDrumSynth" and r.get("decl_is_widget"), r)
    check("MULTI_INSTANCE set by zw.export", r.get("multi_instance") is not None, r)
    check("imported again (same PIN): the copy reused", r.get("reused") is True, r)

    other = os.path.join(work, "other", "edrumsynth.lv2")
    shutil.copytree(bundle, other, ignore=shutil.ignore_patterns("*.so", "*.ttl", "__pycache__"))
    with open(os.path.join(other, "edrumsynth_uw", "PIN"), "w") as f:
        f.write("0" * 40 + "\n")
    r = run_child(work, bundle, mode="other:" + other)
    check("a bundle with another PIN: its own copy", r.get("other_is_new") is True
          and r.get("other_zw_file", "").startswith(os.path.realpath(other) + os.sep), r)

    ok = installed_copy(src, os.path.join(work, "inst_ok"), api=(0, 9))
    r = run_child(work, bundle, extra=ok)
    check("installed uniwidgets with API 0.9: preferred", r.get("zw") == "uniwidgets"
          and r.get("zw_file", "").startswith(os.path.realpath(ok) + os.sep) and r.get("private") == [], r)
    check("installed uniwidgets: the placeholder class", r.get("placeholder") is True, r)

    for name, kw in (("API 0.1", {"api": (0, 1)}), ("API 1.0", {"api": (1, 0)}), ("broken", {"broken": True})):
        d = installed_copy(src, os.path.join(work, "inst_" + re.sub(r"\W", "_", name)), **kw)
        r = run_child(work, bundle, extra=d)
        check(f"installed uniwidgets {name}: the private copy", r.get("zw") == "edrumsynth_uw"
              and r.get("export") == "zynthian_widget_EDrumSynth", r)

    bare = os.path.join(work, "bare", "edrumsynth.lv2")
    shutil.copytree(bundle, bare, ignore=shutil.ignore_patterns("*.so", "*.ttl", "__pycache__", "edrumsynth_uw"))
    r = run_child(work, bare)
    check("no uniwidgets, no private copy: ImportError", "no uniwidgets" in r.get("error", ""), r)

    if failures:
        raise SystemExit(f"{len(failures)} failures")
    print("all widget checks passed")


if __name__ == "__main__":
    main()
