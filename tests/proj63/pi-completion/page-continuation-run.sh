#!/usr/bin/env bash
set -euo pipefail
p=$(cd "$(dirname "$0")" && pwd)
l=/home/zhoujingyi/proj63-vm-stage1
d=$l/page-continuation-1210
f=$l/http-epoll.jyRXpu/frozen-inputs
out=${1:?fresh directory}
shift
if (($# == 0)); then set -- 09ef fe90 9f0e e0f9 f9e0 0ef9; fi
python3 "$p/boot.py" --progress "$l/helper-shared.SPh569/tool/scx_lockcoop" --lab "$l" --kernel "$f/kernels/slow-pi" --base "$l/phase4-sql.N1z0Nk/root.cpio" --generator "$f/db/build-native/usr/gen_init_cpio" --fixture "$d/fixture" --candidate "$l/completion-sched.XKVwQk/tool/scx_lockcoop" --senior "$l/phase1-final.TBtum6/orig-tool/scx_lockcoop" --next "$l/helper-v2.MgClgE/tool/scx_lockcoop" --out "$out" --settle-clock --groups "$@"
