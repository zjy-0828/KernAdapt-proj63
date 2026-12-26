#!/usr/bin/env bash
# build.sh ARCHIVE FRESH_LAB baseline|head|reclaim [HISTORICAL_PATCH]
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd -P)
repo=$(cd "$here/../../.." && pwd -P)
archive=$(realpath "${1:?archive}"); lab=$(realpath -m "${2:?fresh lab}"); mode=${3:?mode}
[[ ! -e $lab ]]
case $mode in
  baseline|head) [[ $# == 4 ]]; variant=patched ;;
  reclaim) [[ $# == 3 ]]; variant=optimized ;;
  *) exit 2 ;;
esac
mkdir -p "$lab/build" "$lab/frozen/tests/proj63/auto-reader-vm" "$lab/frozen/kernel/patches/proj63"
suite="$lab/frozen/tests/proj63/auto-reader-vm"
cp "$here/../auto-reader-vm"/{prepare-source.sh,fixture.c} "$suite/"
cp "$here/../rwsem-progress-check/fixture.c" "$lab/frozen/fixture.c"
patches=(ordinary-rwsem-pi rwsem-reader-pi)
[[ $mode == baseline ]] || patches+=(rwsem-reader-fast)
[[ $mode != reclaim ]] || patches+=(rwsem-writer-progress)
for patch in "${patches[@]}"; do cp "$repo/kernel/patches/proj63/$patch.patch" "$lab/frozen/kernel/patches/proj63/"; done
if [[ $mode != reclaim ]]; then cp "$4" "$lab/frozen/candidate.patch"; fi
bash "$suite/prepare-source.sh" "$archive" "$lab/source" "$variant"
if [[ $mode == head ]]; then patch --batch --fuzz=0 -d "$lab/source" -p1 < "$lab/frozen/kernel/patches/proj63/rwsem-reader-fast.patch"; fi
if [[ $mode != reclaim ]]; then patch --batch --fuzz=0 -d "$lab/source" -p1 < "$lab/frozen/candidate.patch"; fi
install -m644 "$lab/frozen/fixture.c" "$lab/source/kernel/locking/proj63_progress_check.c"
echo 'obj-y += proj63_progress_check.o' >> "$lab/source/kernel/locking/Makefile"
sed -e '/CONFIG_PROJ63_MUTEX_VM_TEST/d' -e 's/CONFIG_NR_CPUS=2/CONFIG_NR_CPUS=4/' "$here/../mutex-vm/guest.config" > "$lab/build/fragment"
printf 'CONFIG_%s=y\n' PROJ63_RWSEM_PI PROJ63_RWSEM_READER_PI DEBUG_RWSEMS DEBUG_ATOMIC_SLEEP DETECT_HUNG_TASK DETECT_HUNG_TASK_BLOCKER >> "$lab/build/fragment"
export KBUILD_BUILD_USER=proj63 KBUILD_BUILD_HOST=guestlab KBUILD_BUILD_VERSION=1 KBUILD_BUILD_TIMESTAMP='2025-12-01 00:00:00 UTC'
km=(make -s --no-print-directory -C "$lab/source" O="$lab/build" ARCH=x86_64)
"${km[@]}" KCONFIG_ALLCONFIG="$lab/build/fragment" allnoconfig > "$lab/config.log" 2>&1
for sym in PROVE_LOCKING DEBUG_RT_MUTEXES DEBUG_RWSEMS PROJ63_RWSEM_PI PROJ63_RWSEM_READER_PI SMP; do grep -qx "CONFIG_$sym=y" "$lab/build/.config"; done
"${km[@]}" -j"${JOBS:-6}" bzImage > "$lab/compile.log" 2>&1 || { tail -50 "$lab/compile.log"; exit 1; }
sed "s@^file /init .*@file /init $here/../auto-reader-vm/guest-init 0755 0 0@" "$here/../compat-fair-vm/initramfs.list" > "$lab/build/initramfs.list"
"$lab/build/usr/gen_init_cpio" -t 0 "$lab/build/initramfs.list" > "$lab/build/initramfs.cpio"
(cd "$lab" && sha256sum build/.config build/arch/x86/boot/bzImage build/initramfs.cpio source/kernel/locking/{proj63_progress_check.c,rwsem.c,rwbase_rt.c} source/include/linux/rwsem.h frozen/kernel/patches/proj63/*.patch > inputs.sha256)
echo "BUILT $mode"
