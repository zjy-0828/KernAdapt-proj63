#!/usr/bin/env bash
# Instrument the already patched lean source in a new directory. No hook is
# applied to a performance image or the production patch.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd -P)
src_lab=$(realpath "${1:?supply the candidate perf build}")
lab=$(realpath -m "${2:?supply a new diagnostic directory}")
qroot=$(realpath "${3:?supply the original lab with qemu/usr}")
mkdir "$lab"
cp -a --reflink=auto "$src_lab/source" "$lab/source"
src="$lab/source"
install -m644 "$here/late_reader.c" "$src/kernel/locking/proj63_late_reader.c"
echo 'obj-y += proj63_late_reader.o' >> "$src/kernel/locking/Makefile"
python3 - "$src/kernel/locking/rwbase_rt.c" <<'PY'
import sys
from pathlib import Path
p=Path(sys.argv[1])
s=p.read_text()
pos=s.index("static void __sched __rwbase_read_unlock")
s=s[:pos]+"""extern void proj63_diag_before_last(struct rwbase_rt *);
extern void proj63_diag_after_select(struct rwbase_rt *, struct task_struct *);
"""+s[pos:]
pos=s.index("raw_spin_lock_irq(&rtm->wait_lock);",s.index("static void __sched __rwbase_read_unlock"))
s=s[:pos]+"if (private_gate)\n\t\tproj63_diag_before_last(rwb);\n\t"+s[pos:]
pos=s.index("if (owner)\n",pos)
s=s[:pos]+"if (private_gate)\n\t\tproj63_diag_after_select(rwb, owner);\n\t"+s[pos:]
p.write_text(s)
PY
mkdir "$lab/build"
cp "$src_lab/build-rwlock/.config" "$lab/build/.config"
"$src/scripts/config" --file "$lab/build/.config" --set-val NR_CPUS 4
km=(make -s --no-print-directory -C "$src" O="$lab/build" ARCH=x86_64)
export KBUILD_BUILD_USER=proj63 KBUILD_BUILD_HOST=guestlab KBUILD_BUILD_TIMESTAMP='2025-12-01 00:00:00 UTC' KBUILD_BUILD_VERSION=1
"${km[@]}" olddefconfig
grep -qx CONFIG_NR_CPUS=4 "$lab/build/.config"
if grep -qx CONFIG_DEBUG_RT_MUTEXES=y "$lab/build/.config"; then exit 1; fi
"${km[@]}" -j"${JOBS:-10}" bzImage
usr="$qroot/qemu/usr"
export LD_LIBRARY_PATH="$usr/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export QEMU_MODULE_DIR="$usr/lib/x86_64-linux-gnu/qemu"
kernel="$lab/build/arch/x86/boot/bzImage"
initrd="$src_lab/build-rwlock/initramfs.cpio"
for boot in 1 2 3; do
    serial="$lab/boot-$boot.serial.txt"
    timeout 65 "$usr/bin/qemu-system-x86_64" -L "$usr/share/qemu" -bios "$usr/share/seabios/bios-256k.bin" \
        -machine pc -accel tcg -cpu max -smp 4 -m 384M -nodefaults -no-user-config -nic none -display none -monitor none -serial stdio -no-reboot \
        -kernel "$kernel" -initrd "$initrd" -append 'console=ttyS0,115200 loglevel=7 rdinit=/init panic=1 oops=panic nokaslr clocksource=hpet' > "$serial" 2>&1
    grep -F 'P63_STALE done ordinary=8 delayed=8' "$serial"
    grep -F 'Power down' "$serial"
    if grep -Ei 'kernel panic|BUG:|Oops:|WARNING:.*at |possible circular locking' "$serial"; then exit 1; fi
done
sha256sum "$kernel" "$initrd" "$lab/build/.config" "$src/kernel/locking/rwbase_rt.c" "$src/kernel/locking/proj63_late_reader.c" "$lab"/*.serial.txt > "$lab/images.sha256"
