#!/usr/bin/env bash
set -euo pipefail
p=$(cd "$(dirname "$0")" && pwd)
l=/home/zhoujingyi/proj63-vm-stage1
d=$l/bg-arithmetic-1209
f=$l/http-epoll.jyRXpu/frozen-inputs
python3 "$p/boot.py" --progress "$d/switch-tool/scx_lockcoop" --lab "$l" --kernel "$f/kernels/slow-pi" --base "$l/phase4-sql.N1z0Nk/root.cpio" --generator "$f/db/build-native/usr/gen_init_cpio" --fixture "$d/bg-1" --candidate "$l/completion-sched.XKVwQk/tool/scx_lockcoop" --senior "$l/phase1-final.TBtum6/orig-tool/scx_lockcoop" --next "$l/helper-v2.MgClgE/tool/scx_lockcoop" --out "${1:?fresh directory}" --settle-clock --groups 09q q90 9q0 0q9 q09 90q
