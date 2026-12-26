#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Assemble a disposable tree with the same relative paths as the research tools.
set -euo pipefail
export LC_ALL=C
here=$(dirname "$(realpath "$0")")
root=$(realpath "$here/../../..")
out=$(realpath -m "${1:?new directory outside checkout}")
case "$out/" in "$root/"*) echo "Use a new directory outside checkout" >&2; exit 2;; esac
cd "$root"
rc=kernel/patches/stage4-scoped
extra=kernel/patches/stage4-enhanced
tests=tests/proj63/stage4-scoped
(cd "$here"; sha256sum -c inputs.sha256)
for dir in "$rc" "$extra"; do (cd "$dir"; sha256sum -c series.sha256); done
mkdir "$out"
ln -s "$root" "$out/origin"
cp -R --parents kernel/patches/stage3 "$rc" "$tests" \
    tests/proj63/stage3/{review/review.patch,pressure.c,udf-init.c} \
    tests/proj63/latency16/bench.c "$out"
cp "$extra"/000*.patch "$out/$rc/"
cat "$extra/series.sha256" >> "$out/$rc/series.sha256"
cp "$here"/*.{c,py} "$out/$tests/"
cd "$out/$tests"
patch --batch --forward --fuzz=0 -p1 < "$here/fixtures.patch"
sha256sum --strict -c "$here/fixtures.sha256"
