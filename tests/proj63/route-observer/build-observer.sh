#!/usr/bin/env bash
# Build a read-only observer using the archived host-side libbpf headers/library.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd -P)
host=$(realpath "${1:?extracted host-tools directory}")
out=$(realpath -m "${2:?fresh output directory}")
[[ $# == 2 && ! -e $out ]]
mkdir -p "$out"
clang -O2 -g -target bpf -mcpu=v3 -D__TARGET_ARCH_x86 -I/usr/include/x86_64-linux-gnu -c "$here/edge.bpf.c" -o "$out/edge.bpf.o"
gcc -O2 -I"$host/include" -o "$out/edge_loader" "$here/loader.c" "$host/libbpf.a" -lelf -lz -pthread
