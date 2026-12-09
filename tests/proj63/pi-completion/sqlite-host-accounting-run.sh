#!/usr/bin/env bash
set -euo pipefail
p=$(cd "$(dirname "$0")" && pwd)
l=/home/zhoujingyi/proj63-vm-stage1
d=$l/sqlite-overlap-restore-1210
f=$l/http-epoll.jyRXpu/frozen-inputs
out=${1:?fresh directory}
shift
if (($# == 0)); then set -- ef fe fe ef ef fe; fi
python3 "$p/boot.py" --progress "$l/helper-shared.SPh569/tool/scx_lockcoop" --lab "$l" --kernel "$f/kernels/slow-pi" --base "$l/phase4-sql.N1z0Nk/root.cpio" --generator "$f/db/build-native/usr/gen_init_cpio" --fixture "$d/fixture" --candidate "$l/completion-sched.XKVwQk/tool/scx_lockcoop" --senior "$l/phase1-final.TBtum6/orig-tool/scx_lockcoop" --next "$l/helper-v2.MgClgE/tool/scx_lockcoop" --out "$out" --host-accounting --settle-clock --groups "$@"
