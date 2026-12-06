#!/usr/bin/env bash
# Rootless Ubuntu 22.04 fallback. Use the installed apt indices to verify debs.
set -eu -o pipefail
base=${1:?usage: local-qemu.sh ABSOLUTE_LAB_DIRECTORY}
mkdir -p "$base/debs" "$base/qemu"
for p in qemu-system-x86 qemu-system-common qemu-system-data seabios libslirp0 libfdt1 libpmem1 librdmacm1 libibverbs1 libndctl6 libdaxctl1 libnl-route-3-200; do
    meta=$(apt-cache --no-all-versions show "$p")
    path=$(awk '/^Filename:/ {print $2; exit}' <<<"$meta")
    sha=$(awk '/^SHA256:/ {print $2; exit}' <<<"$meta")
    file="$base/debs/${path##*/}"
    if [[ ! -f $file ]]; then
        curl -fLsS --retry 2 "https://archive.ubuntu.com/ubuntu/$path" -o "$file.part"
        printf '%s  %s\n' "$sha" "$file.part" | sha256sum --check
        mv "$file.part" "$file"
    fi
    printf '%s  %s\n' "$sha" "$file" | sha256sum --check
    dpkg-deb -x "$file" "$base/qemu"
done
LD_LIBRARY_PATH="$base/qemu/usr/lib/x86_64-linux-gnu" "$base/qemu/usr/bin/qemu-system-x86_64" --version
