#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd -P)
archive=$(realpath "${1:?archive}") lab=$(realpath -m "${2:?lab}")
shift 2
patched=patched
if [[ ${1:-} == --optimized ]]; then patched=optimized; shift; fi
modes=("$@"); if (( ! ${#modes[@]} )); then modes=(native off on); fi
mkdir -p "$lab"
export KBUILD_BUILD_USER=proj63 KBUILD_BUILD_HOST=guestlab KBUILD_BUILD_TIMESTAMP='2025-12-01 00:00:00 UTC' KBUILD_BUILD_VERSION=1
for mode in "${modes[@]}"; do
  case $mode in native) variant=native;; off|on) variant=$patched;; *) exit 2;; esac
  source="$lab/source-$variant"; out="$lab/build-$mode"
  if [[ ! -e $source ]]; then bash "$here/prepare-source.sh" "$archive" "$source" "$variant"; fi
  cmp "$source/kernel/locking/proj63_auto_readers.c" "$here/fixture.c"
  mkdir -p "$out"
  sed -e '/CONFIG_PROJ63_MUTEX_VM_TEST/d' -e 's/CONFIG_NR_CPUS=2/CONFIG_NR_CPUS=4/' "$here/../mutex-vm/guest.config" > "$out/fragment"
  printf 'CONFIG_%s=y\n' PROJ63_AUTO_READER_VM_TEST DETECT_HUNG_TASK DETECT_HUNG_TASK_BLOCKER DEBUG_ATOMIC_SLEEP DEBUG_RWSEMS >> "$out/fragment"
  if [[ $variant != native ]]; then printf 'CONFIG_%s=y\n' PROJ63_RWSEM_PI >> "$out/fragment"; fi
  if [[ $mode == on ]]; then echo CONFIG_PROJ63_RWSEM_READER_PI=y >> "$out/fragment"; fi
  km=(make -s --no-print-directory -C "$source" O="$out" ARCH=x86_64)
  "${km[@]}" KCONFIG_ALLCONFIG="$out/fragment" allnoconfig
  for sym in PROJ63_AUTO_READER_VM_TEST PROVE_LOCKING DEBUG_RWSEMS DETECT_HUNG_TASK_BLOCKER DEBUG_ATOMIC_SLEEP PREEMPT SMP; do grep -qx "CONFIG_$sym=y" "$out/.config"; done
  if [[ $mode == on ]]; then grep -qx CONFIG_PROJ63_RWSEM_READER_PI=y "$out/.config"; fi
  "${km[@]}" -j"${JOBS:-16}" bzImage
  sed "s@^file /init .*@file /init $here/guest-init 0755 0 0@" "$here/../compat-fair-vm/initramfs.list" > "$out/initramfs.list"
  "$out/usr/gen_init_cpio" -t 0 "$out/initramfs.list" > "$out/initramfs.cpio"
  (cd "$out" && sha256sum .config arch/x86/boot/bzImage initramfs.cpio > image.sha256)
  echo "BUILT $mode"
done
