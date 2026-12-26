#!/bin/bash
# SPDX-License-Identifier: MIT
set -euo pipefail
cd "$(dirname "$0")/../.."
d=$(mktemp -d -t proj63-context.XXXXXXXX)
trap 'python3 -c "import shutil,sys;shutil.rmtree(sys.argv[1])" "$d"' EXIT
pkg=${GCC_DEBS:-/var/cache/apt/archives}
mkdir "$d/toolchain"
cp envr/configs/jammy-gcc11.sha256 "$d/toolchain/"
while read -r digest name; do
  if test -f "$pkg/$name"; then
    cp "$pkg/$name" "$d/toolchain/$name"
  else
    curl -fLsS --retry 2 "https://snapshot.ubuntu.com/ubuntu/20261201T000000Z/pool/main/g/gcc-11/$name" -o "$d/toolchain/$name"
  fi
done < envr/configs/jammy-gcc11.sha256
(cd "$d/toolchain" && sha256sum --strict -c jammy-gcc11.sha256)
cp envr/docker/{Dockerfile,.dockerignore} "$d/"
# Materialise the precise compatibility paths for both classic Docker and BuildKit.
mkdir -p "$d/docker" "$d/patches/proj63"
cp -Lr envr/docker/mixed11 "$d/docker/"
cp -L kernel/patches/proj63/ordinary-{mutex,rwsem}-pi.patch "$d/patches/proj63/"
cp -Lr --parents \
 tests/proj63/{mixed-vm,mutex-vm} evidence/proj63/2026-12-12-mixed11 "$d/"
docker build --network="${BUILD_NETWORK:-default}" --build-arg "BASE_IMAGE=${BASE_IMAGE:-ubuntu:22.04}" \
  --platform linux/amd64 -t "${IMAGE:-kernadapt-mixed11:local}" "$d"
docker run --rm --network none "${IMAGE:-kernadapt-mixed11:local}" check-tools
