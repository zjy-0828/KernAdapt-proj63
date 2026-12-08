#!/usr/bin/env bash
# Recreate the SQL candidate directly from the unmodified upstream source.
set -euo pipefail
archive=$(realpath "${1:?Linux 6.18 tar.xz}")
out=$(realpath -m "${2:?new output directory}")
repo=$(cd "$(dirname "$0")/../../.." && pwd)
e="$repo/evidence/proj63/2026-12-08-candidate-sql"
echo "9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b  $archive" | sha256sum -c
mkdir "$out"; mkdir "$out/source" "$out/build"
tar -xf "$archive" -C "$out/source" --strip-components=1
gzip -dc "$e/sql-kernel.patch.gz" | patch -d "$out/source" -p1 --fuzz=0
(cd "$out/source" && sha256sum -c "$e/kernel-files.sha256")
cp "$e/sql.config" "$out/build/.config"
export KBUILD_BUILD_USER=proj63 KBUILD_BUILD_HOST=route-probe KBUILD_BUILD_VERSION=1
export KBUILD_BUILD_TIMESTAMP='2025-12-01 00:00:00 UTC'
make -s -C "$out/source" O="$out/build" ARCH=x86_64 olddefconfig
cmp "$e/sql.config" "$out/build/.config"
make -s -C "$out/source" O="$out/build" ARCH=x86_64 -j"${JOBS:-4}" bzImage
sha256sum "$out/build/arch/x86/boot/bzImage"
