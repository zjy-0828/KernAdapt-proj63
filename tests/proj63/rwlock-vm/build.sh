#!/usr/bin/env bash
# Build both non-RT guest images from one patched v6.18 tree in a fresh lab.
set -euo pipefail
here=$(cd -- "$(dirname -- "$0")" && pwd -P)
archive=$(realpath "${1:?usage: build.sh LINUX_6.18_ARCHIVE NEW_LAB}")
lab=$(realpath -m "${2:?supply a new lab directory}")
[[ $# == 2 && ! -e $lab/source && ! -e $lab/build-off && ! -e $lab/build-on ]] || { echo 'use a fresh lab' >&2; exit 2; }
digest=9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b
printf '%s  %s\n' "$digest" "$archive" | sha256sum -c
busybox=$(realpath "${BUSYBOX:-$(command -v busybox)}")
if readelf -l "$busybox" | grep 'Requesting program interpreter' >/dev/null; then
    echo 'a static BusyBox is required' >&2
    exit 2
fi
patchdir=$here/../../../kernel/patches/proj63
mkdir -p "$lab/source"
tar -xf "$archive" -C "$lab/source" --strip-components=1
for patchname in ordinary-rwsem-pi thread-rwlock-pi; do
    patch -d "$lab/source" -p1 --fuzz=0 <"$patchdir/$patchname.patch"
done
install -m644 "$here/fixture.c" "$lab/source/kernel/locking/proj63_rwlock_fixture.c"
source_id=$( { printf '%s\n' "$digest"; sha256sum "$patchdir/ordinary-rwsem-pi.patch" "$patchdir/thread-rwlock-pi.patch" "$here/fixture.c" | cut -d' ' -f1; } | sha256sum | cut -d' ' -f1 )
export KBUILD_BUILD_USER=proj63 KBUILD_BUILD_HOST=guestlab KBUILD_BUILD_TIMESTAMP='2025-12-01 00:00:00 UTC' KBUILD_BUILD_VERSION=1
for arm in off on; do
    out=$lab/build-$arm
    mkdir "$out"
    sed -e '/CONFIG_PROJ63_MUTEX_VM_TEST/d' -e 's/CONFIG_NR_CPUS=2/CONFIG_NR_CPUS=4/' "$here/../mutex-vm/guest.config" > "$out/fragment"
    cat >> "$out/fragment" <<FRAGMENT
CONFIG_PROJ63_RWSEM_PI=y
CONFIG_PROJ63_RWLOCK_VM_TEST=y
CONFIG_PROC_SYSCTL=y
CONFIG_DEBUG_ATOMIC_SLEEP=y
CONFIG_DETECT_HUNG_TASK=y
CONFIG_DETECT_HUNG_TASK_BLOCKER=y
FRAGMENT
    if [[ $arm == on ]]; then echo CONFIG_PROJ63_RWLOCK_PI=y >> "$out/fragment"; fi
    km=(make --no-print-directory -C "$lab/source" O="$out" ARCH=x86_64)
    "${km[@]}" KCONFIG_ALLCONFIG="$out/fragment" allnoconfig
    for sym in PROC_SYSCTL PROJ63_RWSEM_PI RT_MUTEXES DEBUG_RWSEMS SMP PREEMPT PROVE_LOCKING DETECT_HUNG_TASK_BLOCKER PROJ63_RWLOCK_VM_TEST; do
        grep -qx "CONFIG_$sym=y" "$out/.config"
    done
    if grep -Eq '^CONFIG_(PREEMPT_RT|PROJ63_MUTEX_PI)=y' "$out/.config"; then exit 1; fi
    if [[ $arm == on ]]; then grep -qx CONFIG_PROJ63_RWLOCK_PI=y "$out/.config"; fi
    printf '%s\n' "$source_id" > "$out/proj63-source"
    "${km[@]}" -j"${JOBS:-12}" bzImage
    cat > "$out/initramfs.list" <<LIST
dir /bin 0755 0 0
dir /dev 0755 0 0
dir /proc 0755 0 0
dir /sys 0755 0 0
nod /dev/console 0600 0 0 c 5 1
nod /dev/null 0666 0 0 c 1 3
file /bin/busybox $busybox 0755 0 0
file /init $here/guest-init 0755 0 0
LIST
    "$out/usr/gen_init_cpio" -t 0 "$out/initramfs.list" > "$out/initramfs.cpio"
    (cd "$out" && sha256sum .config arch/x86/boot/bzImage initramfs.cpio > image.sha256)
done
