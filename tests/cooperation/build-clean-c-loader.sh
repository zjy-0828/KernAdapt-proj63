#!/bin/bash
set -euo pipefail
if [[ $# != 5 ]]; then
  echo "usage: $0 PROJECT_ROOT LINUX_SOURCE SCHED_EXT_HEADERS BUILT_SCX_DIR NEW_OUTPUT" >&2
  exit 2
fi
repo=$(realpath "$1")
tree=$(realpath "$2")
headers=$(realpath "$3")
build=$(realpath "$4")
mkdir "$5"
out=$(realpath "$5")
scx="$repo/src/lockcoop/src/sched_ext"
cd "$out"
# Set LOCKCOOP_PROBE_ABI=legacy to compile the original non-lockdep sections.
case "${LOCKCOOP_PROBE_ABI:-clean-c}" in
  clean-c) flags=(-DLOCKCOOP_LOCKDEP_PROBES);;
  legacy) flags=();;
  *) echo "unknown probe ABI" >&2; exit 2;;
esac
clang-14 -mcpu=v3 -O2 -g -target bpf -D__TARGET_ARCH_x86 "${flags[@]}" \
  -I"$build/include" -I"$headers/include" -I"$tree/tools/include" \
  -I"$tree/tools/include/uapi" -I/usr/include/x86_64-linux-gnu \
  -c "$scx/scx_lockcoop.bpf.c" -o scx_lockcoop.bpf.o
"$build/sbin/bpftool" gen skeleton scx_lockcoop.bpf.o name scx_lockcoop >scx_lockcoop.bpf.skel.h
gcc -g -O2 -rdynamic -pthread -I"$out" -I"$build/include" -I"$headers/include" \
  -I"$tree/tools/lib" -I"$tree/tools/include" -I"$tree/tools/include/uapi" \
  "$scx/scx_lockcoop.c" "$build/obj/libbpf/libbpf.a" -lelf -lz -o scx_lockcoop
gcc -I"$scx/include" -shared -fPIC -O2 "$scx/lockcoop_user_sync.c" -o liblockcoop_sync.so
sha256sum scx_lockcoop scx_lockcoop.bpf.o liblockcoop_sync.so
