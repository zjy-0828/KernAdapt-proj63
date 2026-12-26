#!/usr/bin/env bash
# Rebuild against the same archived configs and pristine Linux 6.18.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd -P)
repo=$(cd "$here/../../.." && pwd -P)
inputs=$(realpath "${3:?extracted frozen inputs directory}")
archive=$(realpath "${1:?Linux 6.18 archive}")
lab=$(realpath -m "${2:?new lab directory}")
[[ $# == 3 && ! -e $lab ]]
mkdir -p "$lab"
src="$lab/source"
mkdir "$src" "$lab/patches"
echo "9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b  $archive" | sha256sum -c
tar -xf "$archive" -C "$src" --strip-components=1
for n in ordinary-mutex-pi ordinary-rwsem-pi rwsem-reader-pi rwsem-reader-fast rwsem-writer-progress; do
 cp "$repo/kernel/patches/proj63/$n.patch" "$lab/patches/"
 if [[ $n == ordinary-rwsem-pi ]]; then
    # Both foundational patches add a fixture/config at EOF. Keep the mutex
    # additions aside until the ordinary rwsem patch has seen the base EOF.
    for x in kernel/Kconfig.locks kernel/locking/Makefile; do
       tar -xOf "$archive" "linux-6.18/$x" > "$src/$x.base"
       diff --new-line-format='%L' --unchanged-line-format='' --old-line-format='' "$src/$x.base" "$src/$x" > "$src/$x.mutex_tail" || [[ $? == 1 ]]
       cp "$src/$x.base" "$src/$x"
    done
 fi
 patch --batch --fuzz=0 -d "$src" -p1 < "$lab/patches/$n.patch"
done
for x in kernel/Kconfig.locks kernel/locking/Makefile; do cat "$src/$x.mutex_tail" >> "$src/$x"; done
cp "$repo/tests/proj63/route-observer/proj63_route_probe.c" "$lab/proj63_route_probe.c"
cp "$lab/proj63_route_probe.c" "$src/kernel/locking/proj63_route_probe.c"
echo 'obj-y += proj63_route_probe.o' >> "$src/kernel/locking/Makefile"
python3 "$here/prepare-fixtures.py" "$repo" "$src"
export KBUILD_BUILD_USER=proj63 KBUILD_BUILD_HOST=route-probe KBUILD_BUILD_VERSION=1 KBUILD_BUILD_TIMESTAMP='2025-12-01 00:00:00 UTC'
for arm in native off on; do
 case "$arm" in native) out=build-native;; off) out=build-writer;; on) out=build-reader;; esac
 mkdir "$lab/$out"; cp "$inputs/$arm/config" "$lab/$out/.config"
 make -s -C "$src" O="$lab/$out" olddefconfig
 cmp "$inputs/$arm/config" "$lab/$out/.config"
 make -s -C "$src" O="$lab/$out" -j"${JOBS:-6}" bzImage
 sha256sum "$lab/$out/arch/x86/boot/bzImage"
done
