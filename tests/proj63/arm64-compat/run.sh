#!/usr/bin/env bash
# Boot the shared compatibility fixture on four emulated ARM64 CPUs.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd -P)
repo=$(cd "$here/../../.." && pwd -P)
archive=$(realpath "${1:?pass the Linux 6.18 source archive}")
lab=$(realpath -m "${2:?pass a new output directory}")
cc=${CROSS_COMPILE:-aarch64-linux-gnu-}
qemu=${QEMU_AARCH64:-qemu-system-aarch64}
mkdir "$lab"
mkdir "$lab/source"
printf '%s  %s\n' 9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b "$archive" | sha256sum -c
tar -xf "$archive" -C "$lab/source" --strip-components=1
for patchname in ordinary-mutex-pi ordinary-rwsem-pi; do
    patch -d "$lab/source" --batch --fuzz=0 -p1 < "$repo/kernel/patches/proj63/$patchname.patch"
done
# Both extensions append at the same end of the common Kconfig.
cfg="$lab/source/kernel/Kconfig.locks"
cp "$cfg" "$lab/common.kconfig"
patch -d "$lab/source" --batch --fuzz=0 -p1 < "$repo/kernel/patches/proj63/reader-group/reader-group.patch"
tail -n "+$(( $(wc -l < "$lab/common.kconfig") + 1 ))" "$cfg" > "$lab/reader.include"
grep -Fxq 'source "kernel/locking/Kconfig.proj63_readers"' "$lab/reader.include"
cp "$lab/common.kconfig" "$cfg"
patch -d "$lab/source" --batch --fuzz=0 -p1 < "$repo/kernel/patches/proj63/thread-rwlock-pi.patch"
cat "$lab/reader.include" >> "$cfg"
install -m644 "$here/../compat-fair-vm/compat.c" "$lab/source/kernel/locking/proj63_compat_fixture.c"
echo 'obj-y += proj63_compat_fixture.o' >> "$lab/source/kernel/locking/Makefile"
# A standalone PID 1 only signals a successful boot and powers off.
cat > "$lab/init.S" <<'ASM'
.section .text
.global _start
_start:
    mov x0, #1
    adr x1, msg
    mov x2, #20
    mov x8, #64
    svc #0
    ldr w0, =0xfee1dead
    ldr w1, =0x28121969
    ldr w2, =0x4321fedc
    mov x3, #0
    mov x8, #142
    svc #0
1:  b 1b
msg: .ascii "P63_ARM64_USERSPACE\n"
ASM
"${cc}gcc" -static -nostdlib -Wl,--build-id=none "$lab/init.S" -o "$lab/init"
export KBUILD_BUILD_USER=proj63 KBUILD_BUILD_HOST=guestlab KBUILD_BUILD_TIMESTAMP='2025-12-01 00:00:00 UTC' KBUILD_BUILD_VERSION=1
for mode in off on; do
    out="$lab/$mode"
    mkdir "$out"
    printf 'CONFIG_%s=y\n' ARCH_VIRT EXPERT PRINTK TTY SERIAL_AMBA_PL011 SERIAL_AMBA_PL011_CONSOLE BLK_DEV_INITRD BINFMT_ELF DEVTMPFS PROC_FS SYSFS FUTEX FUTEX_PI RT_MUTEXES PREEMPT DEBUG_KERNEL PROVE_LOCKING > "$out/fragment"
    echo CONFIG_NR_CPUS=4 >> "$out/fragment"
    if [[ $mode == on ]]; then
        printf 'CONFIG_%s=y\n' PROJ63_MUTEX_PI PROJ63_RWSEM_PI PROJ63_RWLOCK_PI PROJ63_READER_GROUP_PI >> "$out/fragment"
        mask=1
    else
        mask=0
    fi
    km=(make -s --no-print-directory -C "$lab/source" O="$out" ARCH=arm64 CROSS_COMPILE="$cc")
    "${km[@]}" KCONFIG_ALLCONFIG="$out/fragment" allnoconfig
    "${km[@]}" -j"${JOBS:-8}" Image
    printf 'dir /dev 0755 0 0\nnod /dev/console 0600 0 0 c 5 1\nfile /init %s/init 0755 0 0\n' "$lab" > "$out/init.list"
    "$out/usr/gen_init_cpio" -t 0 "$out/init.list" > "$out/initramfs.cpio"
    timeout 120 "$qemu" -machine virt,gic-version=2 -accel tcg -cpu cortex-a72 -smp 4 -m 512M -nic none -display none -monitor none -serial stdio -no-reboot -kernel "$out/arch/arm64/boot/Image" -initrd "$out/initramfs.cpio" -append 'console=ttyAMA0 rdinit=/init loglevel=7 panic=1 oops=panic' > "$out/serial.txt" 2>&1
    grep -F "rt=0 mpi=$mask spi=$mask tpi=$mask gpi=$mask prove=1 cpus=4" "$out/serial.txt" | grep 'mutex=768 rwsem=384 thread_rwlock=384.* PASS'
    grep -F P63_ARM64_USERSPACE "$out/serial.txt"
    grep -F 'Power down' "$out/serial.txt"
    if grep -Ei 'kernel panic|BUG:|Oops:|WARNING:.*at |possible circular locking|inconsistent lock state' "$out/serial.txt"; then exit 1; fi
    (cd "$out" && sha256sum .config arch/arm64/boot/Image initramfs.cpio serial.txt > SHA256SUMS)
done
