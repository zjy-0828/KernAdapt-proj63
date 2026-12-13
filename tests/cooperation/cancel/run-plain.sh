#!/usr/bin/env bash
set -euo pipefail
build=$(realpath "${1:?derived build}")
busybox=$(realpath "${2:?static busybox}")
dest=$(realpath -m "${3:?new output dir}")
here=$(cd "$(dirname "$0")" && pwd)
mkdir "$dest"
init=$here/init
mode=${4:-1}
case "$mode" in 1|2|3) ;; *) echo "mode must be 1, 2 or 3" >&2; exit 2 ;; esac
if [[ $mode != 1 ]]; then
  sed "s/echo 1 >/echo $mode >/" "$init" > "$dest/init"
  init=$dest/init
fi
"$build/usr/gen_init_cpio" -t 0 /dev/stdin > "$dest/guest.cpio" <<MEMBERS
dir /bin 0755 0 0
dir /dev 0755 0 0
dir /proc 0755 0 0
dir /sys 0755 0 0
file /init $init 0755 0 0
file /bin/busybox $busybox 0755 0 0
nod /dev/console 0600 0 0 c 5 1
nod /dev/null 0666 0 0 c 1 3
MEMBERS
q=(qemu-system-x86_64)
if [[ -n ${QEMU_ROOT:-} ]]; then
  export LD_LIBRARY_PATH="$QEMU_ROOT/lib/x86_64-linux-gnu" QEMU_MODULE_DIR="$QEMU_ROOT/lib/x86_64-linux-gnu/qemu"
  q=("$QEMU_ROOT/bin/qemu-system-x86_64" -L "$QEMU_ROOT/share/qemu" -bios "$QEMU_ROOT/share/seabios/bios-256k.bin")
fi
timeout 180 "${q[@]}" -machine pc -accel tcg,thread=single -cpu max -smp 6 -m 1536M -nodefaults -no-user-config -nic none -display none -monitor none -serial stdio -no-reboot -kernel "$build/arch/x86/boot/bzImage" -initrd "$dest/guest.cpio" -append 'console=ttyS0,115200 rdinit=/init panic=1 oops=panic loglevel=7 printk.devkmsg=on nokaslr' </dev/null > "$dest/guest.serial" 2>&1
if [[ $mode == 3 ]]; then
  python3 "$here/audit-grant.py" "$dest/guest.serial"
else
  python3 "$here/audit.py" "$dest/guest.serial"
fi
