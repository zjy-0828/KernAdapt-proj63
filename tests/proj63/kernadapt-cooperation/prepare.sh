#!/bin/bash
# SPDX-License-Identifier: MIT
# Codex-assisted guest lab. No installation, no writes to earlier build trees.
set -euo pipefail
t=$(realpath "$(dirname "$0")")
cd "$t/../../.."
lab=${KA_LAB:-$PWD/results/coop}
tree=$lab/linux
archive=${LINUX_TAR:-$HOME/proj63-runtime/cache/linux-6.18.tar.xz}
pins=evidence/proj63/2026-12-16-latency/checks/selected-core.json
mkdir -p "$lab"
if ! test -f "$tree/.ka-f"; then
  mkdir "$tree"
  echo "9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b  $archive" | sha256sum -c -
  tar -xJf "$archive" -C "$tree" --strip-components=1
  while read -r h p; do
    f=kernel/patches/p0-1215/$p
    test -f "$f" || f=kernel/patches/proj63/$p
    echo "$h  $f" | sha256sum -c -
    patch -d "$tree" --forward -p1 --batch --fuzz=0 < "$f"
  done <kernel/patches/p0-1215/patches.sha256
  (cd "$tree" && sha256sum -c "$t/../../../kernel/patches/p0-1215/postimage.sha256")
  while read -r p; do
    patch -d "$tree" --forward -p1 --batch --fuzz=0 < "kernel/patches/latency16/$p"
  done <kernel/patches/latency16/series
  touch "$tree/.ka-f"
fi
python3 - "$tree" "$pins" <<'PY'
from hashlib import sha256
import json,sys
from pathlib import Path
tree=Path(sys.argv[1])
f=json.loads(Path(sys.argv[2]).read_text())
root=Path("kernel/patches/latency16")
if list(f["patches"])!=(root/"series").read_text().splitlines():
    sys.exit("F series drift")
pins={p:h for h,p in (l.split() for l in Path("kernel/patches/p0-1215/postimage.sha256").read_text().splitlines())}
pins.update(f["output"])
for base,table in ((root,f["patches"]),(tree,pins)):
    for name,h in table.items():
        if sha256((base/name).read_bytes()).hexdigest()!=h:
            sys.exit("F drift "+name)
print(f'F verified: {len(f["patches"])} incremental patches and {len(pins)} source files')
(tree.parent/"lock-files.sha256").write_text("".join(f"{h}  {p}\n" for p,h in sorted(pins.items())))
PY
