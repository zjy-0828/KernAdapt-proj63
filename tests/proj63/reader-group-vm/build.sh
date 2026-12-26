#!/usr/bin/env bash
# Build isolated x86-64 guests from a pinned upstream archive. Both arms enable ordinary mutex and rwsem PI.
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
source=$lab/source
mkdir -p "$source"
tar -xf "$archive" -C "$source" --strip-components=1
for name in ordinary-mutex-pi ordinary-rwsem-pi reader-group/reader-group; do
    patch --batch --fuzz=0 -d "$source" -p1 < "$patchdir/$name.patch"
done
cat >> "$source/kernel/Kconfig.locks" <<'KCONFIG'

config PROJ63_READER_GROUP_VM_TEST
	bool "Boot-time reader group PI measurement"
	depends on SMP && PROJ63_MUTEX_PI && PROJ63_RWSEM_PI && DETECT_HUNG_TASK_BLOCKER
	default n
	help
	  Build the gated proj63.readers=1 fixture for disposable two-CPU guests.
KCONFIG
echo 'obj-$(CONFIG_PROJ63_READER_GROUP_VM_TEST) += proj63_reader_fixture.o' >> "$source/kernel/locking/Makefile"
install -m644 "$here/fixture.c" "$source/kernel/locking/proj63_reader_fixture.c"
source_id=$( { printf '%s\n' "$digest"; sha256sum "$patchdir"/ordinary-{mutex,rwsem}-pi.patch "$patchdir/reader-group/reader-group.patch" "$here/build.sh" "$here/fixture.c" | cut -d' ' -f1; } | sha256sum | cut -d' ' -f1 )
export KBUILD_BUILD_USER=proj63 KBUILD_BUILD_HOST=guestlab KBUILD_BUILD_TIMESTAMP='2025-12-01 00:00:00 UTC' KBUILD_BUILD_VERSION=1
for arm in off on; do
    out=$lab/build-$arm
    mkdir "$out"
    sed '/CONFIG_PROJ63_MUTEX_VM_TEST/d' "$here/../mutex-vm/guest.config" > "$out/fragment"
    cat >> "$out/fragment" <<FRAGMENT
CONFIG_PROJ63_READER_GROUP_VM_TEST=y
CONFIG_DETECT_HUNG_TASK=y
CONFIG_DETECT_HUNG_TASK_BLOCKER=y
CONFIG_PROJ63_MUTEX_PI=y
CONFIG_PROJ63_RWSEM_PI=y
CONFIG_PROJ63_READER_GROUP_PI=$( [[ $arm == on ]] && echo y || echo n )
FRAGMENT
    km=(make --no-print-directory -C "$source" O="$out" ARCH=x86_64)
    "${km[@]}" KCONFIG_ALLCONFIG="$out/fragment" allnoconfig
    for sym in RT_MUTEXES SMP PREEMPT PROVE_LOCKING DEBUG_MUTEXES DEBUG_RT_MUTEXES DEBUG_RWSEMS DETECT_HUNG_TASK_BLOCKER PROJ63_MUTEX_PI PROJ63_RWSEM_PI PROJ63_READER_GROUP_VM_TEST; do
        grep -qx "CONFIG_$sym=y" "$out/.config"
    done
    if grep -Eq '^CONFIG_(PREEMPT_RT|SCHED_PROXY_EXEC|PROJ63_RWSEM_VM_TEST)=y' "$out/.config"; then exit 1; fi
    if [[ $arm == on ]]; then
        grep -qx 'CONFIG_PROJ63_READER_GROUP_PI=y' "$out/.config"
    else
        grep -qx '# CONFIG_PROJ63_READER_GROUP_PI is not set' "$out/.config"
    fi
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
