#!/usr/bin/env bash
set -euo pipefail
p=$(cd "$(dirname "$0")" && pwd)
l=/home/zhoujingyi/proj63-vm-stage1
d=${1:?provide fresh output directory}
mkdir -p "$d"
f=$l/http-epoll.jyRXpu/frozen-inputs
for stride in 1 16; do
 python3 - "$p/fixture.c" "$d/bg-$stride.c" "$stride" <<'PY'
from pathlib import Path
import sys
src,out,n=sys.argv[1:]
s=Path(src).read_text()
a='        u64 now=ns(CLOCK_MONOTONIC);'
assert s.count(a)==1
s=s.replace('unsigned previous_phase=0;', 'unsigned previous_phase=0, batches=0;')
s=s.replace(a, f'        if (++batches % {int(n)} != 0) {{\n            atomic_fetch_add_explicit(&b->progress,1,memory_order_relaxed);\n            continue;\n        }}\n'+a)
Path(out).write_text(s)
PY
 gcc -O2 -static -pthread -I"$p" "$d/bg-$stride.c" -o "$d/bg-$stride"
done
for i in 1 2 3 4 5 6; do
 strides="1 16"; order=09
 if ((i % 2 == 0)); then strides="16 1"; order=90; fi
 for stride in $strides; do
  out="$d/block-$i-stride-$stride"
  python3 "$p/boot.py" --progress "$l/helper-shared.SPh569/tool/scx_lockcoop" --lab "$l" --kernel "$f/kernels/slow-pi" --base "$l/phase4-sql.N1z0Nk/root.cpio" --generator "$f/db/build-native/usr/gen_init_cpio" --fixture "$d/bg-$stride" --candidate "$l/completion-sched.XKVwQk/tool/scx_lockcoop" --senior "$l/phase1-final.TBtum6/orig-tool/scx_lockcoop" --next "$l/helper-v2.MgClgE/tool/scx_lockcoop" --out "$out" --settle-clock --groups "$order"
 done
done
