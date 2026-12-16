#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# After dmtry3's zynthian-eka tools/package_pr.py (GPL-3.0): the same flow (release check, fork, branch,
# copy package/Plugins/*, PR via gh), for eDrumSynth's release tags (edrumsynth-vX.Y.Z); --local-catalog
# previews against a local checkout without GitHub.
"""Create or update the pull request in zynthian/zynthian-packages for eDrumSynth.

Reads the catalog entry in package/Plugins/eDrumSynth, checks that the GitHub release it installs (the
script's VERSION, edrumsynth-vX.Y.Z) has the x86_64 and arm64 archives, forks zynthian/zynthian-packages if
needed, copies package/Plugins/* into Plugins/ on branch edrumsynth-<version>, and opens a PR via gh.
Never touches packages.json (the catalog's CI regenerates it after the merge).

This acts on your GitHub account: run it yourself, --dry-run first.

Usage:
    tools/package_pr.py --local-catalog ../zynthian-packages   # no GitHub: the diff against a local checkout
    tools/package_pr.py --dry-run                              # check the release and preview the catalog diff
    tools/package_pr.py --tested-on "Zynthian V5 (Tomita)"     # fork, push, open the PR (asks first)
    tools/package_pr.py --yes
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG_DIR = os.path.join(ROOT, "package", "Plugins")
UPSTREAM = "zynthian/zynthian-packages"
ARCHES = ("x86_64", "arm64")
TAG_PREFIX = "edrumsynth-v"


def die(msg):
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(1)


def run(cmd, cwd=None, capture=False, check=True):
    res = subprocess.run(cmd, cwd=cwd, text=True,
                         stdout=subprocess.PIPE if capture else None,
                         stderr=subprocess.PIPE if capture else None)
    if check and res.returncode != 0:
        detail = (res.stderr or res.stdout or "").strip()
        die(f"command failed ({' '.join(cmd)}): {detail or res.returncode}")
    return res


def load_packages():
    """(tag, version, repo, [(name, symbol)]) of package/Plugins/*, which must agree"""
    if not os.path.isdir(PKG_DIR):
        die(f"missing {PKG_DIR}; run tools/package_version.py first")
    packages, tags, repos = [], set(), set()
    for name in sorted(os.listdir(PKG_DIR)):
        pdir = os.path.join(PKG_DIR, name)
        if not os.path.isdir(pdir):
            continue
        info_path, script_path = os.path.join(pdir, "info.yml"), os.path.join(pdir, f"{name}.sh")
        if not os.path.isfile(info_path) or not os.path.isfile(script_path):
            die(f"incomplete package directory: {pdir}")
        info = open(info_path, encoding="utf-8").read()
        script = open(script_path, encoding="utf-8").read()
        m_ver = re.search(r'^version:\s*"([^"]+)"', info, re.M)
        m_tag = re.search(r'^VERSION="([^"]*)"', script, re.M)
        m_repo = re.search(r'^GITHUB="([^"]+)"', script, re.M)
        m_symbol = re.search(r'^SYMBOL="([^"]+)"', script, re.M)
        if not (m_ver and m_tag and m_repo and m_symbol):
            die(f"missing metadata in {name} (version / VERSION / GITHUB / SYMBOL): a release is needed "
                "(tools/package_version.py X.Y.Z)")
        if m_tag.group(1) != TAG_PREFIX + m_ver.group(1):
            die(f"version mismatch in {name}: info.yml={m_ver.group(1)} vs {name}.sh VERSION={m_tag.group(1)}")
        if "TODO" in info:
            die(f"{info_path} still has TODO placeholders")
        tags.add(m_tag.group(1))
        repos.add(m_repo.group(1))
        packages.append((name, m_symbol.group(1)))
    if not packages:
        die(f"no packages found in {PKG_DIR}")
    if len(tags) != 1 or len(repos) != 1:
        die(f"inconsistent tags or repos in package/Plugins: {sorted(tags)} {sorted(repos)}")
    tag = next(iter(tags))
    return tag, tag[len(TAG_PREFIX):], next(iter(repos)), packages


def check_gh():
    if not shutil.which("gh"):
        die("GitHub CLI 'gh' is not installed (https://cli.github.com/)")
    if run(["gh", "auth", "status"], capture=True, check=False).returncode != 0:
        die("GitHub CLI is not logged in. Run: gh auth login")
    user = run(["gh", "api", "user", "--jq", ".login"], capture=True).stdout.strip()
    if not user:
        die("could not determine GitHub login via gh api user")
    return user


def check_release(repo, tag, packages):
    res = run(["gh", "release", "view", tag, "--repo", repo, "--json", "assets,isDraft,url"],
              capture=True, check=False)
    if res.returncode != 0:
        die(f"GitHub release '{tag}' not found in {repo}. Push tag '{tag}' and wait for CI first.")
    data = json.loads(res.stdout)
    if data.get("isDraft"):
        die(f"GitHub release '{tag}' in {repo} is still a draft")
    assets = {a["name"] for a in data.get("assets", [])}
    missing = [f"{symbol}-lv2-{arch}.tar.gz" for _, symbol in packages for arch in ARCHES
               if f"{symbol}-lv2-{arch}.tar.gz" not in assets]
    if missing:
        die(f"release '{tag}' is missing {', '.join(missing)}")
    return data.get("url", f"https://github.com/{repo}/releases/tag/{tag}")


def copy_packages(dest_plugins_dir, packages):
    os.makedirs(dest_plugins_dir, exist_ok=True)
    for name, _ in packages:
        dst = os.path.join(dest_plugins_dir, name)
        if os.path.exists(dst):
            shutil.rmtree(dst)
        shutil.copytree(os.path.join(PKG_DIR, name), dst)


def build_pr_body(repo, tag, release_url, tested_on):
    lines = [
        "Adds `Plugins/eDrumSynth`: synthesized drums, the open-source LXR drum engine as an LV2 instrument, "
        "with its zynthian widget, help page and factory presets inside the bundle.",
        "",
        f"- **Release:** {release_url} (`{tag}`)",
        f"- **Source:** https://github.com/{repo} (`lxrdrums/`)",
        "- `PACKAGE_TYPE=lv2_plugin` (`zynpackage_lib.sh`); bundles built by the repository's CI "
        "(Debian trixie, x86_64 and arm64 with `-mcpu=cortex-a72`).",
        "- License: GPL-3.0-only. The bundle includes a copy of the uniwidgets Tk runtime "
        "(GPL-3.0-or-later) used by the widget, as a private package.",
    ]
    if tested_on:
        lines.append(f"- **Tested on:** {tested_on}")
    lines += ["- AI-assisted (Claude).", "",
              "`packages.json` is left untouched for the catalog CI."]
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="check the release and show the catalog diff; push nothing")
    ap.add_argument("--local-catalog", metavar="DIR",
                    help="no GitHub at all: show the diff against a local zynthian-packages checkout (its HEAD)")
    ap.add_argument("--yes", "-y", action="store_true", help="skip the confirmation before pushing and opening the PR")
    ap.add_argument("--upstream", default=UPSTREAM, help=f"target catalog repo (default: {UPSTREAM})")
    ap.add_argument("--branch", help="branch name in your fork (default: edrumsynth-<version>)")
    ap.add_argument("--tested-on", default="", help="device/image info to include in the PR description")
    ap.add_argument("--skip-release-check", action="store_true", help="skip checking the GitHub release assets")
    args = ap.parse_args()

    tag, version, repo, packages = load_packages()
    branch = args.branch or f"edrumsynth-{version}"
    print(f"eDrumSynth package: release {tag} ({repo})")

    if args.local_catalog:
        with tempfile.TemporaryDirectory(prefix="edrumsynth-package-pr-") as tmp:
            catalog_dir = os.path.join(tmp, "zynthian-packages")
            run(["git", "clone", "-q", "--depth", "1", "file://" + os.path.abspath(args.local_catalog), catalog_dir])
            copy_packages(os.path.join(catalog_dir, "Plugins"), packages)
            run(["git", "add", "Plugins"], cwd=catalog_dir)
            stat = run(["git", "diff", "--cached", "--stat"], cwd=catalog_dir, capture=True).stdout.strip()
            print("\nChanges to the local catalog's HEAD:\n" + (stat or "(none)"))
            print("\n[local] Nothing sent. PR body:\n\n" + build_pr_body(repo, tag, f"https://github.com/{repo}/releases/tag/{tag}",
                                                                           args.tested_on))
        return

    user = check_gh()
    print(f"GitHub user: {user}")
    if args.skip_release_check:
        release_url = f"https://github.com/{repo}/releases/tag/{tag}"
        print("Release check: skipped")
    else:
        release_url = check_release(repo, tag, packages)
        print(f"Release check: OK ({len(packages) * len(ARCHES)} archives in {release_url})")

    with tempfile.TemporaryDirectory(prefix="edrumsynth-package-pr-") as tmp:
        catalog_dir = os.path.join(tmp, "zynthian-packages")
        print(f"Cloning {args.upstream} (shallow)...")
        run(["gh", "repo", "clone", args.upstream, catalog_dir, "--", "--depth", "1"])
        run(["git", "checkout", "-b", branch], cwd=catalog_dir)
        copy_packages(os.path.join(catalog_dir, "Plugins"), packages)
        run(["git", "add", "Plugins"], cwd=catalog_dir)
        if not run(["git", "status", "--short"], cwd=catalog_dir, capture=True).stdout.strip():
            print(f"{args.upstream} is already up to date with package/Plugins ({tag}). Nothing to do.")
            return
        print("\nChanges to catalog:")
        print(run(["git", "diff", "--cached", "--stat"], cwd=catalog_dir, capture=True).stdout.strip())
        if args.dry_run:
            print(f"\n[dry-run] Would fork {args.upstream}, push branch '{branch}' to {user}/zynthian-packages, "
                  f"and open a PR to {args.upstream}:main.")
            return
        if not args.yes:
            reply = input(f"\nPush branch '{branch}' to {user}/zynthian-packages and open PR to {args.upstream}? [y/N] ")
            if reply.strip().lower() not in ("y", "yes"):
                print("Aborted.")
                return

        fork_repo = f"{user}/{args.upstream.split('/', 1)[1]}"
        print(f"Ensuring fork {fork_repo} exists...")
        run(["gh", "repo", "fork", args.upstream, "--clone=false"], capture=True)
        proto = run(["gh", "config", "get", "git_protocol"], capture=True, check=False).stdout.strip()
        fork_url = f"git@github.com:{fork_repo}.git" if proto == "ssh" else f"https://github.com/{fork_repo}.git"
        run(["git", "remote", "add", "fork", fork_url], cwd=catalog_dir)
        run(["git", "fetch", "fork", branch], cwd=catalog_dir, capture=True, check=False)
        title = f"Add eDrumSynth {version}"
        run(["git", "commit", "-m", title], cwd=catalog_dir)
        print(f"Pushing branch '{branch}' to {fork_repo}...")
        run(["git", "push", "-u", "--force-with-lease", "fork", branch], cwd=catalog_dir)

        existing = run(["gh", "pr", "list", "--repo", args.upstream, "--head", f"{user}:{branch}", "--state", "open",
                        "--json", "url"], capture=True).stdout.strip()
        existing_prs = json.loads(existing) if existing else []
        if existing_prs:
            print(f"Updated existing PR: {existing_prs[0]['url']}")
            return
        pr_url = run(["gh", "pr", "create", "--repo", args.upstream, "--head", f"{user}:{branch}", "--base", "main",
                      "--title", title, "--body", build_pr_body(repo, tag, release_url, args.tested_on)],
                     capture=True).stdout.strip()
        print(f"PR created: {pr_url}")


if __name__ == "__main__":
    main()
