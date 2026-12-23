#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
o=$1/out
e=$1/evidence
mkdir -p "$e"
cp "$o"/{.config,fragment,image.sha256} "$1/lock-files.sha256" "$e/"
(cd "$o"; sha256sum -c image.sha256)
for round in 1 2 3; do
 for mode in check chaincheck; do
  base="$e/$round-$mode"
  [[ ! -e $base.serial ]]
  cmd=(qemu-system-aarch64 -machine virt,gic-version=2 -accel tcg -cpu cortex-a72 -smp 6 -m 512M -nic none -display none -monitor none -serial stdio -no-reboot -kernel "$o/arch/arm64/boot/Image" -initrd "$o/initramfs.cpio" -append "console=ttyAMA0 rdinit=/init loglevel=7 panic=1 oops=panic p63.$mode=1")
  printf '%q ' "${cmd[@]}" > "$base.command"
  rc=0
  timeout -k 10s 240s "${cmd[@]}" > "$base.serial" 2>&1 || rc=$?
  echo "$rc" > "$base.exit"
  echo "$round $mode exit=$rc"
  grep -E 'P63|panic|BUG:|WARNING:|Power down' "$base.serial" | tail -15 || true
 done
done
python3 judge.py "$e"
