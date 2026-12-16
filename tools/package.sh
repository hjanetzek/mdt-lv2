#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only
# Build eDrumSynth and package it as a self-contained LV2 bundle for the zynthian package catalog
# (zynthian-packages, see PACKAGING.md). After dmtry3's zynthian-eka tools/package.sh (GPL-3.0), with
# CMake instead of make and one plugin:
#
#   dist/lv2/edrumsynth.lv2/                  the bundle: the plugin, its TTL and presets, its zynthian widget
#       zynthian_widget_edrumsynth.py         (declared as a zyngui:widget UI in manifest.ttl) with its help
#       edrumsynth_uw/                        page, and the widget's private copy of uniwidgets' Tk runtime
#   dist/edrumsynth-lv2-<arch>.tar.gz         the archive the catalog installs (arch: x86_64 or arm64)
#
# usage: tools/package.sh [--no-test]
#
# Release build in dist/build (Ninja when there, else make), ctest (unless --no-test), cmake --install
# into dist/stage, the bundle copied to dist/lv2. EDRUMSYNTH_AARCH64_CPU (environment): the arm64 -mcpu
# (the CI sets cortex-a72, so the binary runs on Raspberry Pi 4 and 5); empty: the build's own flags.
# Used by the GitHub CI (.github/workflows/build.yml); works the same on any Linux with the build
# dependencies (PACKAGING.md).

set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DIST="$ROOT/dist"
SYMBOL="edrumsynth"
URI="https://github.com/hjanetzek/mdt-lv2/edrumsynth"
TEST=1
[ "${1:-}" = "--no-test" ] && TEST=0

case "$(uname -m)" in
    aarch64) ARCH="arm64" ;;
    x86_64) ARCH="x86_64" ;;
    *) ARCH="$(uname -m)" ;;
esac

GEN=()
command -v ninja >/dev/null && GEN=(-G Ninja)
echo "=== $SYMBOL ($ARCH${EDRUMSYNTH_AARCH64_CPU:+, -mcpu=$EDRUMSYNTH_AARCH64_CPU})"
cmake -S "$ROOT/lxrdrums" -B "$DIST/build" "${GEN[@]}" -DCMAKE_BUILD_TYPE=Release \
    -DEDRUMSYNTH_AARCH64_CPU="${EDRUMSYNTH_AARCH64_CPU:-}"
cmake --build "$DIST/build" -j "$(nproc)"
if [ $TEST = 1 ]; then
    ctest --test-dir "$DIST/build" --output-on-failure -j "$(nproc)"
fi
rm -rf "$DIST/stage"
DESTDIR="$DIST/stage" cmake --install "$DIST/build" --prefix /usr

# Plain copy of the installed bundle
B="$DIST/lv2/$SYMBOL.lv2"
mkdir -p "$DIST/lv2"
rm -rf "$B"
cp -R "$DIST/stage/usr/lib/lv2/$SYMBOL.lv2" "$B"

# Sanity checks: the bundle has its binary, TTL files and widget
for f in manifest.ttl "$SYMBOL.ttl" "$SYMBOL.so" presets.ttl patterns.ttl "zynthian_widget_$SYMBOL.py" \
    "zynthian_widget_$SYMBOL.html" edrumsynth_uw/__init__.py edrumsynth_uw/LICENSE edrumsynth_uw/PIN; do
    test -s "$B/$f" || { echo "missing $B/$f" >&2; exit 1; }
done
grep -q "<$URI>" "$B/manifest.ttl"
grep -qE "zyngui(:|#)widget" "$B/manifest.ttl" || { echo "zyngui:widget not declared" >&2; exit 1; }
if find "$B" -name __pycache__ -o -type l | grep -q .; then
    echo "$B has __pycache__ or symlinks" >&2; exit 1
fi

tar -C "$DIST/lv2" --sort=name --owner=0 --group=0 --numeric-owner -czf "$DIST/$SYMBOL-lv2-$ARCH.tar.gz" "$SYMBOL.lv2"
echo "Packaged: $DIST/$SYMBOL-lv2-$ARCH.tar.gz ($(du -sh --apparent-size "$B" | cut -f1) installed)"
