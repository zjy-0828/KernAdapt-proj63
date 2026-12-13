#!/usr/bin/env bash
set -euo pipefail
arc=$(realpath "${1:?Linux 6.18 tar.xz required}")
work=$(realpath -m "${2:?new output directory required}")
kit=$(cd "$(dirname "$0")/../../kernel/locking/rwlock" && pwd)
echo "9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b  $arc" | sha256sum -c -
mkdir "$work"
cd "$work"
tar -xf "$arc"
cd linux-6.18
patch -p1 --fuzz=0 < "$kit/linux-6.18-v5.patch"
python3 - "$kit/postimage.json" <<'CHECK'
import hashlib, json, sys
from pathlib import Path
for path, expected in json.loads(Path(sys.argv[1]).read_text())["files"].items():
    if hashlib.sha256(Path(path).read_bytes()).hexdigest() != expected:
        sys.exit("source postimage mismatch: " + path)
CHECK
for arm in A B C; do
    out=$work/build-$arm
    mkdir "$out"
    cp "$kit/$arm.config" "$out/.config"
    make O="$out" olddefconfig
    cmp "$out/.config" "$kit/$arm.config"
    make O="$out" -j"${JOBS:-8}" bzImage
done
