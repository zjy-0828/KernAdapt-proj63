#!/bin/bash
# SPDX-License-Identifier: MIT
# Compile the repository sources against this guest's BTF and matching upstream libbpf.
set -euo pipefail
t=$(realpath "$(dirname "$0")")
cd "$t/../../.."
lab=${KA_LAB:-$PWD/results/coop}
k=$lab/linux
src=$PWD/src/lockcoop/src/sched_ext
v=$lab/${1:-diag}/vmlinux
d=$lab/bpf
out=$d/build
mkdir -p "$d"
make -j"${JOBS:-12}" -C "$k/tools/sched_ext" O="$d" VMLINUX_BTF="$v" "$out/include/vmlinux.h"
bp=$out/sbin/bpftool
flags=()
[[ ${KA_PLAIN:-0} == 1 ]] || flags+=(-DLOCKCOOP_KA_LAB)
clang-14 "${flags[@]}" -O2 -g -D__TARGET_ARCH_x86 -mlittle-endian -mcpu=v3 -target bpf \
  -I"$src/include" -I"$k/tools/sched_ext/include" -I"$k/tools/sched_ext/include/bpf-compat" \
  -I"$out/include" -I"$k/tools/include/uapi" -I"$k/tools/include" \
  -idirafter /usr/include/x86_64-linux-gnu -Wall -Wno-compare-distinct-pointer-types \
  -c "$src/scx_lockcoop.bpf.c" -o "$d/scx_lockcoop.bpf.o"
"$bp" gen skeleton "$d/scx_lockcoop.bpf.o" name scx_lockcoop > "$d/scx_lockcoop.bpf.skel.h"
gcc "${flags[@]}" -O2 -g -rdynamic -pthread -Wall -Werror -I"$d" -I"$src/include" -I"$out/include" \
  -I"$k/tools/lib" -I"$k/tools/include" -I"$k/tools/include/uapi" -I"$k/tools/sched_ext/include" \
  "$src/scx_lockcoop.c" "$out/obj/libbpf/libbpf.a" -lelf -lz -o "$d/scx_lockcoop"
sha256sum "$v" "$d"/scx_lockcoop{,.bpf.o} "$src"/scx_lockcoop{,.bpf}.c "$src"/include/scx/*.h >"$d/identity.sha256"
head -3 "$d/identity.sha256"
