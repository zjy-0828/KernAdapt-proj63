#!/bin/bash
# SPDX-License-Identifier: MIT
# Apply ONLY to the verified R tree, with no active build.
set -euo pipefail
here=$(realpath "$(dirname "$0")")
cd "$1"
f=kernel/locking/rwsem.c
echo "1d9b6ca7595bb3d8bbe75d46124e8d7531357c2e9a7e009d85da9dc7ed68953b  $f" | sha256sum -c -
patch -p1 --batch --fuzz=0 --forward < "$here/first4.patch"
sha256sum -c "$here/first4.sha256"
patch -p1 --batch --fuzz=0 -R < "$here/first4.patch"
grep '  kernel/locking/rwsem.c$' "$here/review.sha256" | sha256sum -c -
patch -p1 --batch --fuzz=0 --forward < "$here/first4.patch"
sha256sum -c "$here/first4.sha256"
