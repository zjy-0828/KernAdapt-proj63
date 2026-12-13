#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../.."
root=${READER_BUILD:?set READER_BUILD to a directory containing build-A,B,C}
busy=${BUSYBOX:-/usr/bin/busybox}
out=$(mktemp -d -t reader-live.XXXXXXXX)
echo "Result: $out"
bash tests/rwlock/initrd.sh "$root/build-A/usr/gen_init_cpio" "$busy" "$out/initrd"
if [[ -d ${QEMU_LAB:-$HOME/proj63-vm-stage1}/qemu/usr ]]; then export QEMU_ROOT=${QEMU_ROOT:-${QEMU_LAB:-$HOME/proj63-vm-stage1}/qemu/usr}; fi
for arm in A B C; do
  python3 -B tests/rwlock/run.py "$arm" "$root/build-$arm" "$out/initrd" "$out/boot-$arm"
done
