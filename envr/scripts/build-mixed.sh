#!/bin/bash
# SPDX-License-Identifier: MIT
set -euo pipefail
linux=$(realpath "${LINUX:?set LINUX to the Linux 6.18 tar.xz}")
busy=$(realpath "${BUSYBOX:-/usr/bin/busybox}")
test -f "$linux" && test -f "$busy" || exit 2
image=${IMAGE:-kernadapt-mixed11:local}
work=$(realpath -m "${WORK:?set WORK to a new path}")
mkdir "$work"
mkdir "$work/source" "$work/job"
printf 'WORK=%s\n' "$work"
df -h "$work"
if test -d /mnt/d; then df -h /mnt/d; fi
idpair=${BUILD_OWNER:-$(id -u):$(id -g)}
if [ "$(id -u)" = 0 ] && [ "$idpair" != "0:0" ]; then chown "$idpair" "$work" "$work/source" "$work/job"; fi
run=(docker run --rm --network none --platform linux/amd64 --read-only --user "$idpair" --tmpfs /tmp:rw,mode=1777)
docker image inspect --format '{{.Id}}' "$image" > "$work/image.id"
docker run --rm --network none --entrypoint dpkg-query "$image" -W > "$work/packages.tsv"
"${run[@]}" -v "$linux:/inputs/linux-6.18.tar.xz:ro" -v "$work/source:/mixed-source" "$image" prepare 2>&1 | tee "$work/prepare.log"
"${run[@]}" -v "$work/source:/mixed-source:ro" -v "$busy:/b3in/busybox:ro" -v "$work/job:/job" "$image" build 2>&1 | tee "$work/build.log"
(cd "$work/job/build-11"; sha256sum .config arch/x86/boot/bzImage usr/gen_init_cpio initramfs.cpio) > "$work/artifacts.sha256"
