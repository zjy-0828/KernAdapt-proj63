#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
export KA_LAB="${1:?absolute run directory}"
[[ $KA_LAB = /* && $KA_LAB != *" "* ]]
export KBUILD_BUILD_USER=kernadapt KBUILD_BUILD_HOST=arm64lab KBUILD_BUILD_TIMESTAMP='2025-12-01 00:00:00 UTC' KBUILD_BUILD_VERSION=1
bash tests/proj63/kernadapt-cooperation/prepare.sh
s=$KA_LAB/linux
o=$KA_LAB/out
mkdir -p "$o"
cp "$s/kernel/locking/Makefile" "$KA_LAB/Makefile.original"
trap 'cp "$KA_LAB/Makefile.original" "$s/kernel/locking/Makefile"' EXIT
for f in regress chain_check; do
 cp tests/proj63/latency16/$f.c "$s/kernel/locking/ka_$f.c"
 line="obj-y += ka_$f.o"
 grep -Fqx "$line" "$s/kernel/locking/Makefile" || echo "$line" >> "$s/kernel/locking/Makefile"
done
printf 'CONFIG_%s=y\n' ARM64 SMP EXPERT PRINTK TTY SERIAL_AMBA_PL011 SERIAL_AMBA_PL011_CONSOLE BLK_DEV_INITRD BINFMT_ELF DEVTMPFS PROC_FS SYSFS FUTEX FUTEX_PI RT_MUTEXES PREEMPT DEBUG_KERNEL PROVE_LOCKING DEBUG_RWSEMS DEBUG_ATOMIC_SLEEP DETECT_HUNG_TASK DETECT_HUNG_TASK_BLOCKER PROJ63_MUTEX_PI PROJ63_RWSEM_PI PROJ63_RWSEM_READER_PI PROJ63_RWLOCK_PI PROJ63_RWLOCK_READER_PI > "$o/fragment"
echo CONFIG_NR_CPUS=6 >> "$o/fragment"
km=(make -s -C "$s" O="$o" ARCH=arm64 CROSS_COMPILE="${CROSS_COMPILE:-}")
"${km[@]}" KCONFIG_ALLCONFIG="$o/fragment" allnoconfig
while read -r setting; do grep -Fxq "$setting" "$o/.config" || { echo "missing $setting"; exit 1; }; done < "$o/fragment"
"${km[@]}" -j"${JOBS:-6}" Image
"${CROSS_COMPILE:-}gcc" -static -nostdlib -Wl,--build-id=none init.S -o "$o/ka-init"
printf 'dir /dev 0755 0 0\nnod /dev/console 0600 0 0 c 5 1\nfile /init %s/ka-init 0755 0 0\n' "$o" > "$o/init.list"
"$o/usr/gen_init_cpio" -t 0 "$o/init.list" > "$o/initramfs.cpio"
(cd "$o"; sha256sum .config arch/arm64/boot/Image initramfs.cpio > image.sha256)
