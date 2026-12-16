# eDrumSynth in the zynthian package catalog

eDrumSynth can be installed from zynthian's package catalog (webconf → *Library → Packages*), without building
anything on the device. The catalog is [zynthian-packages](https://github.com/zynthian/zynthian-packages): it holds
only the metadata and an install script per package. The plugin itself is downloaded from the GitHub releases of
this repository. The layout and tools follow dmtry3's
[zynthian-eka](https://github.com/dmtry3/zynthian-eka) (its `PACKAGING.md`), whose plugins are in the catalog.
Only eDrumSynth (`lxrdrums/`) is packaged; `va/` is not.

## What is in this repository

| Path | What it does |
| --- | --- |
| `.github/workflows/build.yml` | GitHub CI: on every push and pull request that touches eDrumSynth (`lxrdrums/`, `common/`, the packaging), builds it for x86_64 and arm64 inside Debian trixie (the zynthian OS base), runs its tests, checks the bundle with lilv and keeps the archives as workflow artifacts. A push to `main` publishes them in the rolling `latest` prerelease; a pushed tag `edrumsynth-vX.Y.Z` publishes them in a release with that name (the tag must be eDrumSynth's version and the one in `package/`). |
| `tools/package.sh` | Builds eDrumSynth (CMake, Release), runs ctest, installs it and packages the self-contained bundle: `dist/lv2/edrumsynth.lv2` (the plugin, its TTL and presets, its zynthian widget declared as a `zyngui:widget` UI with its help page, the widget's private copy of uniwidgets) and `dist/edrumsynth-lv2-<arch>.tar.gz`. The CI runs it; it works the same on any Linux with the build dependencies. |
| `tools/check-bundles.py` | Checks the catalog entry and the packaged bundle with lilv (below). Run by the CI. |
| `tools/package_version.py` | Writes the catalog entry for a release into `package/Plugins/eDrumSynth/` (`info.yml`, `eDrumSynth.sh`, `Art/`), with the description taken from eDrumSynth's section of `README.md` and the screenshot `lxrdrums/docs/1-*.png`. |
| `tools/package_pr.py` | Checks the GitHub release archives, forks `zynthian/zynthian-packages` if needed, copies `package/Plugins/*` into `Plugins/` on branch `edrumsynth-<version>`, and opens (or updates) the catalog PR via `gh`. `--local-catalog DIR` previews against a local checkout without GitHub. |
| `package/Plugins/eDrumSynth/` | The catalog entry, ready to copy into zynthian-packages. |

Build dependencies (Debian trixie): `build-essential cmake ninja-build pkg-config python3 lv2-dev`, and for the
checks `liblilv-dev lilv-utils sordi` (lv2lint isn't in Debian: its test is skipped).

arm64 binaries are built with `-mcpu=cortex-a72` (`EDRUMSYNTH_AARCH64_CPU`, an environment variable of
`tools/package.sh` and a CMake cache variable of `lxrdrums/`), so they run on the Raspberry Pi 4 and Pi 5. Other
builds (`cmake` without it, nura's packages) keep the flags of their build.

### What the package installs

The package script uses the catalog's library (`zynpackage_lib.sh`, type `lv2_plugin`):

- downloads `edrumsynth-lv2-<arch>.tar.gz` from the release `VERSION` (`edrumsynth-vX.Y.Z`; the library's URL is
  `https://github.com/hjanetzek/mdt-lv2/releases/download/$VERSION/...`, so eDrumSynth's own tags work as they
  are) and unpacks it into `/zynthian/zynthian-plugins/lv2` (`$ZYNTHIAN_PLUGINS_DIR/lv2`), then enables the
  plugin in the engine list (`zyngine_tool.py -r ENABLE`, done by the library);
- uses the widget declared in the bundle (`zyngui:widget`, `<URI#zyngui>`; zynthian vangelis / tomita), with its
  HTML help page declared by `zyngui:help`; the factory kit and pattern presets are in that same bundle. The
  widget runs on the bundle's private copy of uniwidgets' Tk runtime (`edrumsynth_uw/`, used when no installed
  uniwidgets fits: `lxrdrums/README.md`, *The zynthian widget*). Older zynthians show the controller pages.
- Nothing outside the bundle: no widget links, no user folders, no pip, no other packages.

Uninstall removes only the bundle; user presets (e.g. converted LXR kits in `zynthian-my-data/presets/lv2`) are
kept.

## Publishing a release in the catalog

1. **Set the version** in the code (`lxrdrums/CMakeLists.txt` `project (... VERSION X.Y.Z)`, `MICRO_VERSION` /
   `MINOR_VERSION` in `lxrdrums/tools/gen_ttl.c`, then `cmake --build build --target regenerate`), then the catalog
   entry, and commit:

   ```bash
   tools/package.sh                  # optional: build here so that info.yml gets the measured size
   tools/package_version.py 0.4.1    # VERSION="edrumsynth-v0.4.1" in the script, version: "0.4.1" in info.yml
   git add package && git commit -m "eDrumSynth package: 0.4.1"
   git push
   ```

   webconf offers an update when the `version` in the catalog is greater than the installed one (compared as text).

2. **Tag the release** and push the tag:

   ```bash
   git tag edrumsynth-v0.4.1
   git push origin edrumsynth-v0.4.1
   ```

   The CI builds both architectures and creates the GitHub release `edrumsynth-v0.4.1` with
   `edrumsynth-lv2-x86_64.tar.gz` and `edrumsynth-lv2-arm64.tar.gz`. Wait for it (Actions tab) and check that
   the release has both before going on: the package downloads from it.

3. **Send the pull request to zynthian-packages.** With the GitHub CLI (`gh auth login` once):

   ```bash
   tools/package_pr.py --dry-run                             # check the release and preview the catalog diff
   tools/package_pr.py --tested-on "Zynthian V5 (Tomita)"    # fork, push edrumsynth-<version>, open the PR
   ```

   Or by hand: fork zynthian/zynthian-packages, branch from `upstream/main`, `cp -r package/Plugins/eDrumSynth
   Plugins/`, commit, push, open the PR. Say which release it installs and on which zynthian it was tested. Don't
   edit `packages.json`: the catalog's CI regenerates it after the merge.

   To test before the merge, on a zynthian (as root):

   ```bash
   cd /tmp && git clone --depth 1 https://github.com/zynthian/zynthian-packages.git catalog
   cp -r /path/to/mdt-lv2/package/Plugins/eDrumSynth catalog/Plugins/
   source /zynthian/config/zynthian_envars.sh
   bash catalog/Plugins/eDrumSynth/eDrumSynth.sh install    # also: installed, uninstall
   systemctl restart zynthian
   ```

## The rolling `latest` build

Every push to `main` that touches eDrumSynth replaces the `latest` prerelease (deleted and created again, as
zynthian-eka does) with that build's archives. A package script with `VERSION=""` installs it; the catalog entry
uses releases. When `va/` gets packaged too, its job must publish into the same `latest` release (or the rolling
release must stop deleting other plugins' archives).

## Validation

After `tools/package.sh` (which runs eDrumSynth's ctest: `lxrdrums/README.md`, *Build, test, install*), run
`python3 tools/check-bundles.py` (also run in CI). It

- checks the catalog entry: the screenshot exists, `VERSION` is `edrumsynth-v` + `version`, the symbol, URI and
  content path agree, the script uses the library;
- checks the archive: `edrumsynth.lv2/` at its top, exactly the files of `dist/lv2/edrumsynth.lv2`, no links;
- copies the bundle to a directory with spaces and checks it with lilv: `lv2info` finds the plugin and its
  `zyngui#widget`, `ui:binary` and the help page are in the bundle (an HTML fragment with `<h1>` and `<h2>`),
  lilv resolves `zyngui:help` inside the relocated bundle, every preset of the manifest restores through lilv; no
  symlinks or `__pycache__`;
- imports the widget module from the relocated bundle as zynthian does (`lxrdrums/tests/widget_test.py`: the
  private uniwidgets copy without a system uniwidgets and without tkinter, the preference for an installed
  uniwidgets whose API fits, the clean failure).
