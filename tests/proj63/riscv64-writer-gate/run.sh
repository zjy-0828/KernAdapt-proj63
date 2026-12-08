#!/usr/bin/env bash
set -euo pipefail
src=$(realpath "$1")
out=$(realpath -m "$2")
[[ ! -e "$out" ]] || { echo "Output already exists" >&2; exit 1; }
here=$(cd "$(dirname "$0")" && pwd)
(cd "$src" && sha256sum -c "$here/source.sha256")
mkdir -p "$out/kbuild"
export ARCH=riscv CROSS_COMPILE=riscv64-linux-gnu-
export KBUILD_BUILD_USER=proj63 KBUILD_BUILD_HOST=guestlab KBUILD_BUILD_TIMESTAMP="2025-12-01 00:00:00 UTC" KBUILD_BUILD_VERSION=1
args=(-C "$src" O="$out/kbuild" ARCH=riscv CROSS_COMPILE="$CROSS_COMPILE" CC="${RISCV_CC:-riscv64-linux-gnu-gcc-11}")
cat > "$out/fragment" <<'CFG'
CONFIG_64BIT=y
CONFIG_MMU=y
CONFIG_SMP=y
CONFIG_NR_CPUS=4
CONFIG_ARCH_VIRT=y
CONFIG_PRINTK=y
CONFIG_EXPERT=y
CONFIG_BINFMT_ELF=y
CONFIG_BLK_DEV_INITRD=y
CONFIG_TTY=y
CONFIG_SERIAL_8250=y
CONFIG_SERIAL_8250_CONSOLE=y
CONFIG_SERIAL_OF_PLATFORM=y
CONFIG_DEBUG_KERNEL=y
CONFIG_DEBUG_SPINLOCK=y
CONFIG_PROVE_LOCKING=y
CONFIG_DEBUG_ATOMIC_SLEEP=y
CONFIG_DEBUG_RWSEMS=y
CONFIG_DETECT_HUNG_TASK=y
CONFIG_DETECT_HUNG_TASK_BLOCKER=y
CONFIG_PREEMPT=y
CONFIG_PROJ63_MUTEX_PI=y
CONFIG_PROJ63_RWSEM_PI=y
CONFIG_PROJ63_RWLOCK_PI=y
CONFIG_PROJ63_READER_GROUP_PI=y
CONFIG_POWER_RESET=y
CONFIG_POWER_RESET_SYSCON=y
CONFIG_POWER_RESET_SYSCON_POWEROFF=y
CONFIG_SYSCON_REBOOT_MODE=y
CFG
KCONFIG_ALLCONFIG="$out/fragment" make "${args[@]}" allnoconfig
for k in SMP PROJ63_MUTEX_PI PROJ63_RWSEM_PI PROJ63_RWLOCK_PI PROJ63_READER_GROUP_PI PROVE_LOCKING; do grep -x "CONFIG_$k=y" "$out/kbuild/.config"; done
make "${args[@]}" -j8 Image
cat > "$out/init.S" <<'ASM'
.global _start
_start:
 li a0,1
 lla a1,msg
 li a2,20
 li a7,64
 ecall
 li a0,0xfee1dead
 li a1,0x28121969
 li a2,0x4321fedc
 li a3,0
 li a7,142
 ecall
1: j 1b
msg: .ascii "P63_RISCV_USERSPACE\n"
ASM
riscv64-linux-gnu-as -march=rv64imac -mabi=lp64 -o "$out/init.o" "$out/init.S"
riscv64-linux-gnu-ld -static -e _start -o "$out/init" "$out/init.o"
printf 'file /init %s 0755 0 0\nnod /dev/console 0600 0 0 c 5 1\n' "$out/init" > "$out/cpio.list"
"$out/kbuild/usr/gen_init_cpio" -t 0 "$out/cpio.list" > "$out/initrd"
QEMU=${QEMU:-qemu-system-riscv64}
: "${OPENSBI:?Set OPENSBI to the generic RISC-V fw_dynamic.bin}"
"$QEMU" --version
timeout 180 "$QEMU" -machine virt -accel tcg -smp 4 -m 512M -nic none -display none -serial stdio -monitor none -no-reboot -bios "$OPENSBI" -kernel "$out/kbuild/arch/riscv/boot/Image" -initrd "$out/initrd" -append 'riscv_isa_fallback earlycon=uart8250,mmio,0x10000000 console=ttyS0 rdinit=/init loglevel=7 panic=1 oops=panic' > "$out/serial.txt" 2>&1
python3 "$here/../arm64-writer-gate/judge.py" --userspace-marker P63_RISCV_USERSPACE "$out/serial.txt"
