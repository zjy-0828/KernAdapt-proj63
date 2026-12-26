#!/usr/bin/env bash
# Build isolated x86-64 guests from a pinned upstream archive. Bit order: mutex, rwsem.
set -euo pipefail
here=$(cd -- "$(dirname -- "$0")" && pwd -P)
archive=$(realpath "${1:?usage: build.sh LINUX_6.18_ARCHIVE FRESH_LAB}")
lab=$(realpath -m "${2:?supply a new lab directory}")
if [[ $# != 2 || -e $lab/source ]]; then
    echo 'expected archive and a fresh lab without a source directory' >&2
    exit 2
fi
digest=9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b
printf '%s  %s\n' "$digest" "$archive" | sha256sum -c
busybox=$(realpath "${BUSYBOX:-$(command -v busybox)}")
if readelf -l "$busybox" | grep 'Requesting program interpreter' >/dev/null; then
    echo 'a static BusyBox is required' >&2
    exit 2
fi
patchdir=$here/../../../kernel/patches/proj63
# The pinned Docker build context uses the original guest input layout.
if [[ ! -d $patchdir ]]; then patchdir=$here/../../../patches/proj63; fi
source=$lab/source
mkdir -p "$source"
tar -xf "$archive" -C "$source" --strip-components=1
for name in ordinary-mutex-pi ordinary-rwsem-pi; do
    patch --batch --fuzz=0 -d "$source" -p1 < "$patchdir/$name.patch"
done
cat >> "$source/kernel/Kconfig.locks" <<'KCONFIG'

config PROJ63_MIXED_VM_TEST
	bool "Boot-time mixed mutex/rwsem PI measurement"
	depends on SMP && RT_MUTEXES && DETECT_HUNG_TASK_BLOCKER && !PREEMPT_RT
	default n
	help
	  Build the gated proj63.mixed=1 fixture for disposable two-CPU guests.
KCONFIG
echo 'obj-$(CONFIG_PROJ63_MIXED_VM_TEST) += proj63_mixed_fixture.o' >> "$source/kernel/locking/Makefile"
install -m644 "$here/fixture.c" "$source/kernel/locking/proj63_mixed_fixture.c"
source_id=$( { printf '%s\n' "$digest"; sha256sum "$patchdir"/ordinary-{mutex,rwsem}-pi.patch "$here/build.sh" "$here/fixture.c" | cut -d' ' -f1; } | sha256sum | cut -d' ' -f1 )
export KBUILD_BUILD_USER=proj63 KBUILD_BUILD_HOST=guestlab KBUILD_BUILD_TIMESTAMP='2025-12-01 00:00:00 UTC' KBUILD_BUILD_VERSION=1
for arm in 00 11 01 10; do
    out=$lab/build-$arm
    mkdir "$out"
    sed '/CONFIG_PROJ63_MUTEX_VM_TEST/d' "$here/../mutex-vm/guest.config" > "$out/fragment"
    cat >> "$out/fragment" <<FRAGMENT
CONFIG_PROJ63_MIXED_VM_TEST=y
CONFIG_DETECT_HUNG_TASK=y
CONFIG_DETECT_HUNG_TASK_BLOCKER=y
CONFIG_PROJ63_MUTEX_PI=$( [[ ${arm:0:1} == 1 ]] && echo y || echo n )
CONFIG_PROJ63_RWSEM_PI=$( [[ ${arm:1:1} == 1 ]] && echo y || echo n )
FRAGMENT
    km=(make --no-print-directory -C "$source" O="$out" ARCH=x86_64)
    "${km[@]}" KCONFIG_ALLCONFIG="$out/fragment" allnoconfig
    for sym in RT_MUTEXES SMP PREEMPT PROVE_LOCKING DEBUG_MUTEXES DEBUG_RT_MUTEXES DEBUG_RWSEMS DETECT_HUNG_TASK_BLOCKER PROJ63_MIXED_VM_TEST; do
        grep -qx "CONFIG_$sym=y" "$out/.config"
    done
    if grep -Eq '^CONFIG_(PREEMPT_RT|SCHED_PROXY_EXEC|PROJ63_RWSEM_VM_TEST)=y' "$out/.config"; then exit 1; fi
    printf '%s\n' "$source_id" > "$out/proj63-source"
    "${km[@]}" -j"${JOBS:-24}" bzImage
    cat > "$out/initramfs.list" <<LIST
dir /bin 0755 0 0
dir /dev 0755 0 0
dir /proc 0755 0 0
dir /sys 0755 0 0
nod /dev/console 0600 0 0 c 5 1
nod /dev/null 0666 0 0 c 1 3
file /bin/busybox $busybox 0755 0 0
file /init $here/../mutex-vm/guest-init 0755 0 0
LIST
    "$out/usr/gen_init_cpio" -t 0 "$out/initramfs.list" > "$out/initramfs.cpio"
    (cd "$out" && sha256sum .config arch/x86/boot/bzImage initramfs.cpio > image.sha256)
    echo "Built $arm"
done
