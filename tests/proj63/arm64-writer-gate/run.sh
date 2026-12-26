#!/usr/bin/env bash
# Start from the previous reproducible ARM64 all-on lab; never modify that lab.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd -P)
repo=$(cd "$here/../../.." && pwd -P)
stage=${P63_STAGE:?existing QEMU environment}
old=${P63_REFERENCE:?existing arm64-compat all-on lab}
prefix=${P63_TOOLCHAIN:?extracted ARM64 toolchain}
lab=$(realpath -m "${2:?new output directory}")
export PATH="$prefix/usr/bin:$PATH"
export LD_LIBRARY_PATH="$prefix/usr/lib/x86_64-linux-gnu:$stage/qemu/usr/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export KBUILD_BUILD_USER=proj63 KBUILD_BUILD_HOST=guestlab KBUILD_BUILD_TIMESTAMP='2025-12-01 00:00:00 UTC' KBUILD_BUILD_VERSION=1
patchfile="$repo/kernel/patches/proj63/rwlock-opt/writer-gate.patch"
expected=a063157812674eeaf31dd0257e6413089c11cc1a018aee9c58927ac1feee86a3
oracle="$repo/evidence/proj63/2026-12-06-compat-fair-perf-recheck/arm64"
km=(make -s --no-print-directory -C "$lab/source" O="$lab/out" ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu-)
case ${1:?prepare/build/boot} in
prepare)
  mkdir "$lab"
  cp -a --reflink=auto "$old/source" "$lab/source"
  (cd "$lab/source" && sha256sum -c "$oracle/checked-common-source.sha256")
  echo "$expected  $patchfile" | sha256sum -c
  if [[ ${P63_REFERENCE_ONLY:-0} != 1 ]]; then
    patch --batch --fuzz=0 -p1 -d "$lab/source" < "$patchfile"
  fi
  install -m644 "$here/fixture.c" "$lab/source/kernel/locking/proj63_gate_fixture.c"
  echo "obj-y += proj63_gate_fixture.o" >> "$lab/source/kernel/locking/Makefile"
  mkdir "$lab/out"
  cp "$old/on/fragment" "$lab/out/fragment"
  printf 'CONFIG_%s=y\n' DETECT_HUNG_TASK DETECT_HUNG_TASK_BLOCKER DEBUG_RWSEMS DEBUG_ATOMIC_SLEEP >> "$lab/out/fragment"
  "${km[@]}" KCONFIG_ALLCONFIG="$lab/out/fragment" allnoconfig
  for sym in ARM64 SMP PREEMPT PROVE_LOCKING DEBUG_RWSEMS DEBUG_ATOMIC_SLEEP DETECT_HUNG_TASK_BLOCKER PROJ63_RWLOCK_PI; do
    grep -qx "CONFIG_$sym=y" "$lab/out/.config" || { echo "missing $sym"; exit 1; }
  done
  grep -qx CONFIG_NR_CPUS=4 "$lab/out/.config"
  (cd "$old/on" && sha256sum -c SHA256SUMS)
  cp "$old/on/initramfs.cpio" "$lab/out/"
  aarch64-linux-gnu-gcc --version | head -1
  qemu-system-aarch64 --version | head -1
  "${km[@]}" -j"${JOBS:-14}" Image
  ;;
build)
  install -m644 "$here/fixture.c" "$lab/source/kernel/locking/proj63_gate_fixture.c"
  line='obj-y += proj63_gate_fixture.o'
  grep -Fqx "$line" "$lab/source/kernel/locking/Makefile" || echo "$line" >> "$lab/source/kernel/locking/Makefile"
  "${km[@]}" -j"${JOBS:-14}" Image
  (cd "$lab/out" && sha256sum .config arch/arm64/boot/Image initramfs.cpio > image.sha256)
  (cd "$lab/source" && sha256sum kernel/locking/{rwsem.c,rwbase_rt.c,proj63_gate_fixture.c} include/linux/proj63_thread_rwlock.h > "$lab/source.sha256")
  ;;
boot)
  boot=${3:?new serial basename}
  test ! -e "$lab/$boot.serial.txt"
  (cd "$lab/out" && sha256sum -c image.sha256)
  cmd=(qemu-system-aarch64 -machine virt,gic-version=2 -accel tcg -cpu cortex-a72 -smp 4 -m 512M -nic none -display none -monitor none -serial stdio -no-reboot -kernel "$lab/out/arch/arm64/boot/Image" -initrd "$lab/out/initramfs.cpio" -append 'console=ttyAMA0 rdinit=/init loglevel=7 panic=1 oops=panic')
  printf '%q ' "${cmd[@]}" > "$lab/$boot.command"
  if timeout 90 "${cmd[@]}" > "$lab/$boot.serial.txt" 2>&1; then status=0; else status=$?; fi
  echo "$status" > "$lab/$boot.exit"
  test "$status" = 0
  python3 "$here/judge.py" "$lab/$boot.serial.txt"
  ;;
*) exit 2 ;;
esac
