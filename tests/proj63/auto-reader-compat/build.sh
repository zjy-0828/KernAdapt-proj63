#!/usr/bin/env bash
# The reference is the unchanged four-CPU R3 debug source + build-on image.
set -euo pipefail
here=$(cd -- "$(dirname -- "$0")" && pwd -P)
ref=$(realpath "${1:?existing R3 debug lab}")
lab=$(realpath -m "${2:?new output directory}")
[[ ! -e $lab && ( $# == 2 || ( $# == 3 && $3 == --optimized ) ) ]] || exit 2
repo=$here/../../..
mkdir -p "$lab/build"
cp -a --reflink=auto "$ref/source" "$lab/source"
patches=("$repo/kernel/patches/proj63/rwsem-reader-pi.patch")
if [[ ${3:-} == --optimized ]]; then
    # The R3 private gate already has the empty-write cmpxchg and stale-reader
    # wake check. The common writer patch supplies both for ordinary and
    # private rwsems. Reconcile that overlap only in this combined tree.
    patches+=("$repo/kernel/patches/proj63/rwsem-reader-fast.patch"
              "$here/r3-writer-context.patch"
              "$repo/kernel/patches/proj63/rwsem-writer-progress.patch")
fi
for p in "${patches[@]}"; do
    sha256sum "$p" >> "$lab/inputs.sha256"
    patch --batch --fuzz=0 -d "$lab/source" -p1 < "$p"
done
install -m644 "$here/fixture.c" "$lab/source/kernel/locking/proj63_tryanon.c"
echo 'obj-y += proj63_tryanon.o' >> "$lab/source/kernel/locking/Makefile"
cp "$ref/build-on/.config" "$lab/build/.config"
"$lab/source/scripts/config" --file "$lab/build/.config" -e PROJ63_RWSEM_READER_PI
export KBUILD_BUILD_USER=proj63 KBUILD_BUILD_HOST=guestlab KBUILD_BUILD_TIMESTAMP='2025-12-01 00:00:00 UTC' KBUILD_BUILD_VERSION=1
km=(make --no-print-directory -C "$lab/source" O="$lab/build" ARCH=x86_64)
"${km[@]}" olddefconfig
for key in PROJ63_RWSEM_PI PROJ63_RWSEM_READER_PI PROJ63_RWLOCK_PI PROJ63_RWLOCK_VM_TEST PROVE_LOCKING DEBUG_RWSEMS DEBUG_RT_MUTEXES; do
    grep -qx "CONFIG_$key=y" "$lab/build/.config"
done
"${km[@]}" -j"${JOBS:-12}" bzImage
cp "$ref/build-on/initramfs.cpio" "$lab/build/initramfs.cpio"
(cd "$lab/build" && sha256sum .config arch/x86/boot/bzImage initramfs.cpio > image.sha256)
