#!/usr/bin/env bash
set -euo pipefail
root=$(realpath "${1:?project root}")
orig=$(realpath "${2:?original WSL sched_ext tools}")
out=$(realpath -m "${3:?new output directory}")
mkdir "$out"
cd "$out"
src="$root/src/lockcoop/src/sched_ext"
cp "$src/scx_lockcoop.c" .
# The original WSL build uses three upstream 6.18 kfunc names.
sed -e 's/__COMPAT_scx_bpf_dsq_move_set_slice/scx_bpf_dsq_move_set_slice/g' -e 's/__COMPAT_scx_bpf_dsq_move(/scx_bpf_dsq_move(/g' -e 's/__COMPAT_scx_bpf_task_cgroup/scx_bpf_task_cgroup/g' "$src/scx_lockcoop.bpf.c" > scx_lockcoop.bpf.c
diff -u "$src/scx_lockcoop.bpf.c" scx_lockcoop.bpf.c > wsl-abi.diff || [[ $? == 1 ]]
clang -O2 -g -D__TARGET_ARCH_x86 -mlittle-endian -mcpu=v3 -target bpf -I"$src/include" -I"$orig/include" -I"$orig/include/bpf-compat" -I"$orig/build/include" -I"$orig/../include/uapi" -I"$orig/../../include" -idirafter /usr/include/x86_64-linux-gnu -Wall -Wno-compare-distinct-pointer-types -c scx_lockcoop.bpf.c -o scx.o
bp="$orig/build/sbin/bpftool"
"$bp" gen object linked1.o scx.o
"$bp" gen object linked2.o linked1.o
"$bp" gen object linked3.o linked2.o
cmp linked2.o linked3.o
"$bp" gen skeleton linked3.o name scx_lockcoop > scx_lockcoop.bpf.skel.h
gcc -O2 -g -rdynamic -pthread -Wall -Werror -DHAVE_GENHDR -I"$out" -I"$src/include" -I"$orig/build/include" -I"$orig/../../include/generated" -I"$orig/../lib" -I"$orig/../include" -I"$orig/../include/uapi" -I"$orig/include" scx_lockcoop.c "$orig/build/obj/libbpf/libbpf.a" -lelf -lz -lpthread -o scx_lockcoop
sha256sum scx_lockcoop linked3.o "$src"/scx_lockcoop{,.bpf}.c "$src"/include/scx/lockcoop_mutex_pi{,.bpf}.h > identity.sha256
