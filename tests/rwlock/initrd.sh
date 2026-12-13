#!/usr/bin/env bash
set -euo pipefail
gen=$(realpath "${1:?build-A/usr/gen_init_cpio}")
busybox=$(realpath "${2:?statically linked busybox}")
output=${3:?new initrd.cpio path}
here=$(cd "$(dirname "$0")" && pwd)
if [[ ${4:-reader} == legacy ]]; then here=$here/legacy; fi
set -C
"$gen" -t 0 /dev/stdin > "$output" <<MEMBERS
dir /bin 0755 0 0
dir /dev 0755 0 0
dir /proc 0755 0 0
dir /sys 0755 0 0
file /init $here/init 0755 0 0
file /p63-trigger $here/p63-trigger 0755 0 0
file /bin/busybox $busybox 0755 0 0
nod /dev/console 0600 0 0 c 5 1
nod /dev/null 0666 0 0 c 1 3
MEMBERS
