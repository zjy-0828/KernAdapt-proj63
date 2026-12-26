#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); root=$(cd "$here/../../.." && pwd)
archive=$(realpath "${1:?Linux 6.18 archive}"); lab=$(realpath -m "${2:?new lab}"); config=$(realpath "${3:?6-CPU lean config from stage3 writer arm}")
[[ ! -e "$lab" ]]; mkdir -p "$lab/source"
echo "9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b  $archive" | sha256sum -c
tar -xf "$archive" -C "$lab/source" --strip-components=1
p="$root/kernel/patches/proj63"
for patchfile in "$p/ordinary-rwsem-pi.patch" "$p/thread-rwlock-pi.patch" "$p/rwlock-opt/writer-gate.patch" "$p/rwsem-reader-pi.patch" "$p/rwsem-reader-fast.patch" "$root/tests/proj63/auto-reader-compat/r3-writer-context.patch" "$p/rwsem-writer-progress.patch" "$p/thread-rwlock-observe.patch"; do
 sha256sum "$patchfile" >> "$lab/patches.sha256"
 patch --batch --fuzz=0 -p1 -d "$lab/source" < "$patchfile"
done
python3 "$here/install.py" "$root" "$lab/source"
export KBUILD_BUILD_USER=proj63 KBUILD_BUILD_HOST=route-probe KBUILD_BUILD_VERSION=1 KBUILD_BUILD_TIMESTAMP='2025-12-01 00:00:00 UTC'
for arm in off on; do
 b="$lab/build-$arm"; mkdir "$b"; cp "$config" "$b/.config"
 "$lab/source/scripts/config" --file "$b/.config" -e PROJ63_RWSEM_PI -d PROJ63_RWSEM_READER_PI -e PROJ63_THREAD_RWLOCK_OBSERVE
 if [[ "$arm" == on ]]; then "$lab/source/scripts/config" --file "$b/.config" -e PROJ63_RWLOCK_PI; else "$lab/source/scripts/config" --file "$b/.config" -d PROJ63_RWLOCK_PI; fi
 make -s -C "$lab/source" O="$b" olddefconfig
 grep -qx 'CONFIG_PROJ63_THREAD_RWLOCK_OBSERVE=y' "$b/.config"
 make -s -C "$lab/source" O="$b" -j"${JOBS:-8}" bzImage >"$b/compile.log" 2>&1 || { tail -50 "$b/compile.log"; exit 1; }
 sha256sum "$b/.config" "$b/arch/x86/boot/bzImage"
done
