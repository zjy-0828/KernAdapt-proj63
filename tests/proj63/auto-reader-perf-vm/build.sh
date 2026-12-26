#!/usr/bin/env bash
# usage: build.sh linux-6.18.tar.xz FRESH_LAB [--optimized|--writer-only|--reader-only]
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd -P)
repo=$(cd "$here/../../.." && pwd -P)
archive=$(realpath "${1:?Linux v6.18 archive}")
lab=$(realpath -m "${2:?fresh output directory}")
[[ $# == 2 || $# == 3 ]]
patches=(ordinary-rwsem-pi rwsem-reader-pi)
case ${3:-original} in
  original) ;;
  --optimized) patches+=(rwsem-reader-fast rwsem-writer-progress) ;;
  --writer-only) patches+=(rwsem-writer-progress) ;;
  --reader-only) patches+=(rwsem-reader-fast) ;;
  *) exit 2 ;;
esac
patchfiles=()
for p in "${patches[@]}"; do patchfiles+=("$repo/kernel/patches/proj63/$p.patch"); done
mkdir -p "$lab"
[[ -z $(ls -A "$lab") ]] || { echo "fresh empty lab required" >&2; exit 1; }
mkdir "$lab/patches"
for p in "${patchfiles[@]}"; do cp "$p" "$lab/patches/"; done
export LC_ALL=C TZ=UTC SOURCE_DATE_EPOCH=1764547200
export KBUILD_BUILD_USER=proj63 KBUILD_BUILD_HOST=guestlab KBUILD_BUILD_VERSION=1
export KBUILD_BUILD_TIMESTAMP='2025-12-01 00:00:00 UTC'
echo "9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b  $archive" | sha256sum -c
sha256sum "$archive" "$lab"/patches/*.patch "$here"/{fixture.c,guest-init,build.sh} "$here/../mutex-vm/guest.config" /usr/bin/busybox > "$lab/inputs.sha256"
gcc --version > "$lab/compiler.txt"
for variant in native patched; do
  src="$lab/source-$variant"
  mkdir "$src"
  tar -xf "$archive" -C "$src" --strip-components=1
  if [[ $variant == patched ]]; then
    for p in "${patches[@]}"; do
      patch -d "$src" --fuzz=0 --batch -p1 < "$lab/patches/$p.patch"
    done
  fi
  install -m644 "$here/fixture.c" "$src/kernel/locking/proj63_reader_perf.c"
  echo 'obj-$(CONFIG_PROJ63_READER_PERF_VM_TEST) += proj63_reader_perf.o' >> "$src/kernel/locking/Makefile"
  cat >> "$src/kernel/Kconfig.locks" <<'CFG'

config PROJ63_READER_PERF_VM_TEST
	bool "Disposable public rwsem reader performance fixture"
	depends on SMP && SYSFS && PROC_SYSCTL
	default n
CFG
done
for mode in native off on; do
  src="$lab/source-patched"
  [[ $mode != native ]] || src="$lab/source-native"
  out="$lab/build-$mode"
  mkdir "$out"
  sed -e '/CONFIG_PROJ63_MUTEX_VM_TEST\|CONFIG_PROVE_LOCKING\|CONFIG_DEBUG_MUTEXES\|CONFIG_DEBUG_RT_MUTEXES/d' -e 's/CONFIG_NR_CPUS=2/CONFIG_NR_CPUS=6/' "$here/../mutex-vm/guest.config" > "$out/fragment"
  printf 'CONFIG_%s=y\n' SYSCTL PROC_SYSCTL PROJ63_READER_PERF_VM_TEST >> "$out/fragment"
  [[ $mode == native ]] || echo CONFIG_PROJ63_RWSEM_PI=y >> "$out/fragment"
  [[ $mode != on ]] || echo CONFIG_PROJ63_RWSEM_READER_PI=y >> "$out/fragment"
  km=(make -s --no-print-directory -C "$src" O="$out" ARCH=x86_64)
  "${km[@]}" KCONFIG_ALLCONFIG="$out/fragment" allnoconfig >"$out/configure.log" 2>&1
  for sym in PROJ63_READER_PERF_VM_TEST PROC_SYSCTL SMP PREEMPT HZ_1000; do grep -qx "CONFIG_$sym=y" "$out/.config"; done
  ! grep -Eq '^CONFIG_(PROVE_LOCKING|DEBUG_RT_MUTEXES|DEBUG_MUTEXES|LOCK_STAT|DEBUG_RWSEMS|PREEMPT_RT)=y$' "$out/.config" || exit 1
  "${km[@]}" -j"${JOBS:-18}" bzImage >"$out/compile.log" 2>&1 || { tail -60 "$out/compile.log"; exit 1; }
  sed "s@^file /init .*@file /init $here/guest-init 0755 0 0@" "$here/../compat-fair-vm/initramfs.list" > "$out/initramfs.list"
  "$out/usr/gen_init_cpio" -t 0 "$out/initramfs.list" > "$out/initramfs.cpio"
  (cd "$out" && sha256sum .config arch/x86/boot/bzImage initramfs.cpio > image.sha256)
  echo "BUILT $mode"
done
