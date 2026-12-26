#!/usr/bin/env bash
# Fresh Linux 6.18 tree with all four patches. Identical source for all configurations.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd -P)
repo=$(cd "$here/../../.." && pwd -P)
archive=$(realpath "${1:?archive}") lab=$(realpath -m "${2:?new lab}")
shift 2
if [[ ! -d $lab/source ]]; then
  mkdir -p "$lab/source"
  echo "9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b  $archive" | sha256sum -c
  tar -xf "$archive" --strip-components=1 -C "$lab/source"
  for p in ordinary-mutex-pi ordinary-rwsem-pi thread-rwlock-pi; do
    patch --fuzz=0 --batch -p1 -d "$lab/source" < "$repo/kernel/patches/proj63/$p.patch"
  done
  # Both extensions append to the same end of Kconfig.locks. Apply the reader
  # files unchanged against the exact common baseline, then append its single
  # Kconfig include after the already-applied thread-rwlock stanza.
  p="$repo/kernel/patches/proj63/reader-group/reader-group.patch"
  test "$(sed -n '8p' "$p")" = '+source "kernel/locking/Kconfig.proj63_readers"'
  sed -n '/^--- \/dev\/null/,$p' "$p" | patch --fuzz=0 --batch -p1 -d "$lab/source"
  printf '\nsource "kernel/locking/Kconfig.proj63_readers"\n' >> "$lab/source/kernel/Kconfig.locks"
  cat >> "$lab/source/kernel/locking/Makefile" <<'MAKE'
obj-y += proj63_compat_fixture.o
obj-$(CONFIG_PROJ63_FAIR_VM_TEST) += proj63_fair_fixture.o
MAKE
  cat >> "$lab/source/kernel/Kconfig.locks" <<'KCONFIG'

config PROJ63_FAIR_VM_TEST
	bool "Controlled reader group fairness guest fixture"
	depends on PROJ63_MUTEX_PI && PROJ63_RWSEM_PI && DETECT_HUNG_TASK_BLOCKER
	default n
KCONFIG
fi
install -m644 "$here/compat.c" "$lab/source/kernel/locking/proj63_compat_fixture.c"
if [[ -f $here/fair.c ]]; then install -m644 "$here/fair.c" "$lab/source/kernel/locking/proj63_fair_fixture.c"; fi
export KBUILD_BUILD_USER=proj63 KBUILD_BUILD_HOST=guestlab KBUILD_BUILD_TIMESTAMP='2025-12-01 00:00:00 UTC' KBUILD_BUILD_VERSION=1
modes=("$@"); if (( ! ${#modes[@]} )); then modes=(native rt lean debug control); fi
for mode in "${modes[@]}"; do
  out=$lab/build-$mode; mkdir -p "$out"
  sed -e '/CONFIG_PROJ63_MUTEX_VM_TEST/d' -e 's/CONFIG_NR_CPUS=2/CONFIG_NR_CPUS=4/' "$here/../mutex-vm/guest.config" > "$out/fragment"
  case $mode in
    native) ;;
    rt) sed -i -e '/CONFIG_PREEMPT=y/d' -e '/CONFIG_PREEMPT_RT/d' "$out/fragment"; echo CONFIG_PREEMPT_RT=y >> "$out/fragment" ;;
    debug|control|lean)
      printf 'CONFIG_%s=y\n' PROJ63_MUTEX_PI PROJ63_RWSEM_PI PROJ63_RWLOCK_PI >> "$out/fragment"
      if [[ $mode != control ]]; then echo CONFIG_PROJ63_READER_GROUP_PI=y >> "$out/fragment"; fi
      if [[ $mode == lean ]]; then
        sed -i '/CONFIG_DEBUG_KERNEL=y\|CONFIG_PROVE_LOCKING=y\|CONFIG_DEBUG_MUTEXES=y\|CONFIG_DEBUG_RT_MUTEXES=y/d' "$out/fragment"
      else
        printf 'CONFIG_%s=y\n' DETECT_HUNG_TASK DETECT_HUNG_TASK_BLOCKER DEBUG_ATOMIC_SLEEP PROC_SYSCTL PROJ63_FAIR_VM_TEST >> "$out/fragment"
      fi ;;
    *) exit 2 ;;
  esac
  km=(make -s --no-print-directory -C "$lab/source" O="$out" ARCH=x86_64)
  "${km[@]}" KCONFIG_ALLCONFIG="$out/fragment" allnoconfig
  "${km[@]}" -j"${JOBS:-18}" bzImage
  sed "s@^file /init .*@file /init $here/guest-init 0755 0 0@" "$here/initramfs.list" > "$out/initramfs.list"
  "$out/usr/gen_init_cpio" -t 0 "$out/initramfs.list" > "$out/initramfs.cpio"
  (cd "$out" && sha256sum .config arch/x86/boot/bzImage initramfs.cpio > image.sha256)
  echo "BUILT $mode"
done
