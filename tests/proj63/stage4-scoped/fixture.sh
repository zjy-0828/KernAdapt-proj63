#!/bin/bash
# SPDX-License-Identifier: MIT
# Reproduce the name set for the read-only UDF test on a fresh ISO/UDF image.
set -euo pipefail
out=$(realpath -m "$1")
test ! -e "$out"
d=$(mktemp -d)
for n in $(seq 1 256); do
    printf -v tag '%04d' "$n"
    mkdir "$d/d$tag"
    printf '%s\n' "$tag" > "$d/f$tag"
done
genisoimage -quiet -udf -R -o "$out" "$d"
