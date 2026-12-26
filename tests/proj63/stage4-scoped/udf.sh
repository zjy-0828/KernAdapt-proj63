#!/bin/bash
# SPDX-License-Identifier: MIT
set -eu
r=$(dirname "$(realpath "$0")")
q=${QEMU_ROOT:-$HOME/proj63-runtime/qemu}
: "${DISC:?set DISC}"
: "${IMAGE:?set IMAGE}"
dir=$(mktemp -d)
python3 "$r/udf-init.py" > "$dir/udf.c"
gcc -O2 -static -pthread "$dir/udf.c" -o "$dir/init"
(cd "$dir"; echo init | cpio -o -H newc > guest.cpio)
export LD_LIBRARY_PATH=$q/usr/lib/x86_64-linux-gnu:$q/lib/x86_64-linux-gnu
timeout 40 "$q/usr/bin/qemu-system-x86_64" -L "$q/usr/share/qemu" \
 -bios "$q/usr/share/seabios/bios-256k.bin" -nodefaults -display none -serial stdio \
 -no-reboot -accel kvm -cpu host -m 1024 -smp 6 -initrd "$dir/guest.cpio" -kernel "$IMAGE" \
 -drive file="$DISC",if=virtio,format=raw,readonly=on \
 -append "console=ttyS0 panic=1 nokaslr loglevel=7 ka_udf_id=r2" </dev/null
