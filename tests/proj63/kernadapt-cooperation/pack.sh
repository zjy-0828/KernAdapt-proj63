#!/bin/bash
# SPDX-License-Identifier: MIT
# Generate a small, diskless initramfs with loader and its actual shared libraries.
set -euo pipefail
t=$(realpath "$(dirname "$0")")
cd "$t/../../.."
lab=${KA_LAB:-$PWD/results/coop}
loader=$lab/bpf/scx_lockcoop
bb=${BUSYBOX:-/usr/bin/busybox}
file -L "$bb" | grep -q 'statically linked' || { echo 'static BusyBox required'; exit 1; }
{
  for x in bin dev proc run sys tmp lib lib64 lib/x86_64-linux-gnu; do echo "dir /$x 0755 0 0"; done
  echo 'nod /dev/console 0600 0 0 c 5 1'
  echo 'nod /dev/null 0666 0 0 c 1 3'
  echo "file /init $t/init 0755 0 0"
  echo "file /bin/busybox $bb 0755 0 0"
  echo "file /bin/scx_lockcoop $loader 0755 0 0"
  ldd "$loader" | awk '/=> \//{print $3} $1~/^\//{print $1}' | sort -u | while read -r f; do
    echo "file $f $(realpath "$f") 0755 0 0"
  done
} >"$lab/guest.list"
"$lab/diag/usr/gen_init_cpio" -t 0 "$lab/guest.list" > "$lab/guest.cpio"
sha256sum "$lab/guest.cpio" "$loader"
