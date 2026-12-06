#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd);root=$(cd "$here/../../.." && pwd)
upstream=$(realpath "${1:?original Linux 6.18 sched_ext tools directory with libbpf and bpftool}");out=$(realpath -m "${2:?new output}")
bash "$root/tests/proj63/route-stage1/build-tool.sh" "$root" "$upstream" "$out"
p="$root/src/lockcoop/src/sched_ext"
sha256sum "$p"/scx_lockcoop{,.bpf}.c "$p"/include/scx/{lock_observe.bpf,lockcoop_thread_rwlock.bpf,lockcoop_mutex_pi.bpf,lockcoop_rwsem_pi.bpf}.h "$out"/{scx_lockcoop,linked3.o} >"$out/stage4-inputs.sha256"
