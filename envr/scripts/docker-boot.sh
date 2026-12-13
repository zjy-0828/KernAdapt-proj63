#!/bin/bash
# SPDX-License-Identifier: MIT
set -euo pipefail
cd "$(dirname "$0")/../.."
base=${IMAGE:-kernadapt-mixed11:local}
runner=${RUNNER:-kernadapt-mixed11:qemu}
artifacts=$(realpath "${WORK:?WORK must contain job/build-11}/job/build-11")
test -f "$artifacts/initramfs.cpio"
docker build --network="${BUILD_NETWORK:-default}" --build-arg "BUILDER=$base" \
  -f envr/docker/qemu.Dockerfile -t "$runner" envr/qemu
out=$(mktemp -d "$WORK/qemu.XXXXXXXX")
echo "Live output: $out"
owner=${BUILD_OWNER:-$(id -u):$(id -g)}
if [ "$(id -u)" = 0 ]; then chown "$owner" "$out"; fi
docker image inspect --format '{{.Id}}' "$runner" > "$out/image.id"
docker run --rm --network none --entrypoint dpkg-query "$runner" -W > "$out/packages.tsv"
docker run --rm --network none --read-only --cap-drop ALL --user "$owner" --tmpfs /tmp:rw,mode=1777 \
 -v "$artifacts:/artifacts:ro" -v "$out:/runs" "$runner"
