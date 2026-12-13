#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../.."
kernel=${COOP_KERNEL:-${READER_BUILD:?set COOP_KERNEL or READER_BUILD}/build-C/arch/x86/boot/bzImage}
q=${QEMU_LAB:-$HOME/proj63-vm-stage1}/qemu/usr
args=()
if [[ -x "$q/bin/qemu-system-x86_64" ]]; then
  export LD_LIBRARY_PATH="$q/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" QEMU_MODULE_DIR="$q/lib/x86_64-linux-gnu/qemu"
  args=(--qemu "$q/bin/qemu-system-x86_64" --qemu-data "$q/share/qemu" --bios "$q/share/seabios/bios-256k.bin")
fi
out=$(mktemp -d -t proj63-coop.XXXXXXXX)
echo "Guest output: $out"
for mode in lifecycle workload; do
  python3 -B tests/cooperation/run-clean-c.py "$mode" --kernel "$kernel" --output "$out/$mode" "${args[@]}"
done
