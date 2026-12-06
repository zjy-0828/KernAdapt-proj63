#!/usr/bin/env bash
# Immutable vanilla v6.18 input; output is isolated from all ordinary-mutex labs.
set -euo pipefail
here=$(cd -- "$(dirname -- "$0")" && pwd -P)
archive=$(realpath "${1:?usage: build.sh LINUX_6.18_ARCHIVE NEW_LAB}")
lab=$(realpath -m "${2:?supply a new lab directory}")
[[ $# == 2 && ! -e $lab/src && ! -e $lab/build ]] || { echo 'use a fresh lab' >&2; exit 2; }
digest=9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b
printf '%s  %s\n' "$digest" "$archive" | sha256sum -c
busybox=$(realpath "${BUSYBOX:-$(command -v busybox)}")
if readelf -l "$busybox" | grep 'Requesting program interpreter' >/dev/null; then
    echo 'a static BusyBox is required' >&2
    exit 2
fi
mkdir -p "$lab/src" "$lab/build"
tar -xJf "$archive" -C "$lab/src" --strip-components=1
out=$lab/build
# Reuse the tested QEMU machine configuration, omitting the patched guest fixture.
sed '/CONFIG_PROJ63_MUTEX_VM_TEST/d' "$here/../mutex-vm/guest.config" >"$out/fragment"
echo CONFIG_LOCK_TORTURE_TEST=y >>"$out/fragment"
export KBUILD_BUILD_USER=proj63 KBUILD_BUILD_HOST=guestlab KBUILD_BUILD_TIMESTAMP='2025-12-01 00:00:00 UTC' KBUILD_BUILD_VERSION=1
km=(make --no-print-directory -C "$lab/src" O="$out" ARCH=x86_64)
"${km[@]}" KCONFIG_ALLCONFIG="$out/fragment" allnoconfig
for cfg in SMP PREEMPT TORTURE_TEST LOCK_TORTURE_TEST PROVE_LOCKING; do
    grep -qx "CONFIG_$cfg=y" "$out/.config"
done
if grep -Eq '^CONFIG_(PREEMPT_RT|PROJ63_MUTEX_PI)=y' "$out/.config"; then exit 1; fi
"${km[@]}" -j"${JOBS:-8}" bzImage
cat >"$out/initramfs.list" <<LIST
dir /bin 0755 0 0
dir /dev 0755 0 0
dir /sys 0755 0 0
nod /dev/console 0600 0 0 c 5 1
nod /dev/null 0666 0 0 c 1 3
file /bin/busybox $busybox 0755 0 0
file /init $here/guest-init 0755 0 0
LIST
"$out/usr/gen_init_cpio" -t 0 "$out/initramfs.list" >"$out/initramfs.cpio"
(cd "$out" && sha256sum .config arch/x86/boot/bzImage initramfs.cpio >image.sha256)
cat "$out/image.sha256"
