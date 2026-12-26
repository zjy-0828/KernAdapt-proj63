#!/bin/bash
# SPDX-License-Identifier: MIT
set -eu
r=$(dirname "$(realpath "$0")")
q=${QEMU_ROOT:-$HOME/proj63-runtime/qemu}
: "${IMAGE:?set IMAGE}"
dir=$(mktemp -d)
gcc -Wall -O2 -static -pthread "$r/udf-rw.c" -o "$dir/init"
(cd "$dir"; echo init | cpio -o -H newc > guest.cpio)
"${MKUDFFS:-mkudffs}" --new-file --blocksize=2048 --media-type=hd --udfrev=1.50 --uuid=6300000020261224 "$dir/test.udf" 16384
export LD_LIBRARY_PATH=$q/usr/lib/x86_64-linux-gnu:$q/lib/x86_64-linux-gnu
timeout 50 "$q/usr/bin/qemu-system-x86_64" -L "$q/usr/share/qemu" \
 -bios "$q/usr/share/seabios/bios-256k.bin" -nodefaults -display none -serial stdio \
 -no-reboot -accel kvm -cpu host -m 1024 -smp 6 -initrd "$dir/guest.cpio" -kernel "$IMAGE" \
 -drive file="$dir/test.udf",if=virtio,format=raw,snapshot=on \
 -append "console=ttyS0 panic=1 nokaslr loglevel=7" </dev/null
