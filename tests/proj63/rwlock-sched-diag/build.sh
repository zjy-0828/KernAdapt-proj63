#!/usr/bin/env bash
set -euo pipefail
here=$(cd -- "$(dirname -- "$0")" && pwd -P)
old=$(realpath "${1:?old perf lab}")
new=$(realpath "${2:?new perf lab}")
lab=$(realpath -m "${3:?new diagnostic directory}")
[[ $# == 3 && ! -e $lab ]] || exit 2
mkdir "$lab"
for version in old new; do
    case $version in old) origin=$old;; new) origin=$new;; esac
    dst=$lab/$version
    mkdir "$dst"
    cp -a --reflink=auto "$origin/source" "$dst/source"
    python3 "$here/install.py" "$dst/source"
    (cd "$dst/source" && sha256sum include/linux/{p63_sched_probe.h,proj63_thread_rwlock.h} kernel/sched/core.c kernel/locking/{rtmutex.c,qrwlock.c,rwsem.c,rwbase_rt.c,proj63_perf_fixture.c}) > "$dst/instrumented.sha256"
done
export KBUILD_BUILD_USER=proj63 KBUILD_BUILD_HOST=guestlab KBUILD_BUILD_TIMESTAMP='2025-12-01 00:00:00 UTC' KBUILD_BUILD_VERSION=1
build_version() {
    local v=$1 origin=$2
    shift 2
    for key in "$@"; do
        out=$lab/$v/build-$key
        mkdir "$out"
        cp "$origin/build-$key/.config" "$out/.config"
        km=(make --no-print-directory -C "$lab/$v/source" O="$out" ARCH=x86_64)
        "${km[@]}" olddefconfig
        cmp "$origin/build-$key/.config" "$out/.config"
        "${km[@]}" -j"${JOBS:-12}" bzImage
        cp "$origin/build-$key/initramfs.cpio" "$out/initramfs.cpio"
        sha256sum "$lab/$v/instrumented.sha256" | cut -d' ' -f1 > "$out/proj63-source"
        (cd "$out" && sha256sum .config arch/x86/boot/bzImage initramfs.cpio > image.sha256)
    done
}
build_version old "$old" rwsem rwlock > "$lab/old-build.log" 2>&1 &
p1=$!
build_version new "$new" rwlock > "$lab/new-build.log" 2>&1 &
p2=$!
wait "$p1"; wait "$p2"
