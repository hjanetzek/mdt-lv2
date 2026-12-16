#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Hannes Janetzek
# update_uniwidgets.sh - the copy of uniwidgets' Tk runtime in
# third_party/uniwidgets/ (the bundle's widget runs on it), at the commit in
# third_party/uniwidgets/PIN.
#
#   tools/update_uniwidgets.sh [--check] [SOURCE]
#
# SOURCE: a uniwidgets git checkout or URL (default: $UNIWIDGETS_DIR, else
# https://github.com/hjanetzek/uniwidgets.git). The pinned commit's Tk-path
# files (FILES below) and its LICENSE replace the copy; nothing else of
# uniwidgets is taken (no Qt backend, shim, standalone runner, ports,
# checker). To move the pin: write the new commit id into PIN, run this,
# rebuild and run ctest (the widget tests), commit PIN and the copy together.
# --check: compare the copy with the pinned commit, change nothing (exit 1
# if they differ).
#
# The copy is the library's files unchanged; CMake renames its imports when
# it puts it into the bundle (tools/uw_private.cmake: the package
# edrumsynth_uw, so it can't clash with another widget's uniwidgets).
set -eu

here=$(cd "$(dirname "$0")/.." && pwd)
dest=$here/third_party/uniwidgets
check=0
if [ "${1:-}" = "--check" ]; then
	check=1
	shift
fi
source=${1:-${UNIWIDGETS_DIR:-https://github.com/hjanetzek/uniwidgets.git}}
pin=$(tr -d ' \n' < "$dest/PIN")
[ -n "$pin" ] || { echo "update_uniwidgets: $dest/PIN is empty" >&2; exit 1; }

# the import closure of the Tk path (uniwidgets/__init__.py, core, tk)
FILES="LICENSE
uniwidgets/__init__.py
uniwidgets/core/__init__.py
uniwidgets/core/binding.py
uniwidgets/core/bundle.py
uniwidgets/core/draw.py
uniwidgets/core/gestures.py
uniwidgets/core/layout.py
uniwidgets/core/marks.py
uniwidgets/core/models.py
uniwidgets/core/nodes.py
uniwidgets/core/runtime.py
uniwidgets/core/theme.py
uniwidgets/core/widget.py
uniwidgets/tk/__init__.py"

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
if [ -d "$source/.git" ] || git -C "$source" rev-parse --git-dir >/dev/null 2>&1; then
	repo=$source
else
	git init -q "$tmp/repo"
	git -C "$tmp/repo" fetch -q --depth 1 "$source" "$pin"
	repo=$tmp/repo
fi
commit=$(git -C "$repo" rev-parse --verify "$pin^{commit}")
mkdir "$tmp/new"
# shellcheck disable=SC2086 # FILES: one path per line, no spaces
git -C "$repo" archive "$commit" -- $FILES | tar -xf - -C "$tmp/new"
for f in $FILES; do
	[ -f "$tmp/new/$f" ] || { echo "update_uniwidgets: $f is not in $commit" >&2; exit 1; }
done
cp "$dest/PIN" "$tmp/new/PIN"

if [ $check = 1 ]; then
	if diff -r "$dest" "$tmp/new" >/dev/null; then
		echo "third_party/uniwidgets = uniwidgets $commit"
		exit 0
	fi
	diff -r "$dest" "$tmp/new" >&2 || true
	echo "update_uniwidgets: third_party/uniwidgets differs from uniwidgets $commit" >&2
	exit 1
fi
rm -rf "$dest"
cp -R "$tmp/new" "$dest"
echo "third_party/uniwidgets: uniwidgets $commit ($(grep -m1 '^__version__' "$dest/uniwidgets/__init__.py"))"
