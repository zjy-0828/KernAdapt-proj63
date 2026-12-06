#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd -P)
base=$(realpath "${1:?existing route-observer image lab}")
lab=$(realpath -m "${2:?new private lab}")
[[ $# == 2 && ! -e "$lab" ]]
mkdir -p "$lab"
src="$lab/source"
cp -a --reflink=auto "$base/source" "$src"
cmp "$src/kernel/locking/proj63_route_probe.c" "$here/../route-observer/proj63_route_probe.c"
cp "$here/fixture.c" "$src/kernel/locking/proj63_mutex_action.c"
echo 'obj-y += proj63_mutex_action.o' >> "$src/kernel/locking/Makefile"
export KBUILD_BUILD_USER=proj63 KBUILD_BUILD_HOST=route-probe KBUILD_BUILD_VERSION=1 KBUILD_BUILD_TIMESTAMP='2025-12-01 00:00:00 UTC'
for arm in native pi; do
 b="$lab/build-$arm"
 mkdir "$b"
 cp "$base/build-$arm/.config" "$b/"
 km=(make -s --no-print-directory -C "$src" O="$b" ARCH=x86_64)
 "${km[@]}" olddefconfig > "$b/configure.log" 2>&1
 cmp "$base/build-$arm/.config" "$b/.config"
 "${km[@]}" -j"${JOBS:-12}" bzImage > "$b/compile.log" 2>&1 || { tail -60 "$b/compile.log"; exit 1; }
 sha256sum "$b/.config" "$b/arch/x86/boot/bzImage" | tee -a "$lab/inputs.sha256"
done
sha256sum "$src/kernel/locking/proj63_route_probe.c" "$src/kernel/locking/proj63_mutex_action.c"  "$src/kernel/locking/Makefile" "$base"/patches/*.patch | tee -a "$lab/inputs.sha256"
