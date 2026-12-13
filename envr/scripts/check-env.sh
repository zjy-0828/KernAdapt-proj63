#!/bin/bash
set -eu
uname -srvmo
for t in make bash tar gzip sha256sum python3 cmp; do command -v "$t"; done
python3 -c 'import sys; print(sys.version); sys.exit(sys.version_info < (3,10))'
for t in docker qemu-system-x86_64 busybox gcc pahole clang; do command -v "$t" || echo "optional live/build tool unavailable: $t"; done
if [[ -x ${QEMU_LAB:-$HOME/proj63-vm-stage1}/qemu/usr/bin/qemu-system-x86_64 ]]; then echo "found unpacked guest emulator"; fi
if command -v docker >/dev/null; then docker info --format 'Docker Engine {{.ServerVersion}}' 2>/dev/null || echo 'Docker daemon inaccessible to current user. Use sudo only for Docker targets.'; fi
df -h .
if [[ -d /mnt/d ]]; then df -h /mnt/d; fi
