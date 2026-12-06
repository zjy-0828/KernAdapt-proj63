#!/usr/bin/env bash
set -euo pipefail
base=$(realpath "${1:?stage-1 matched kernel lab}")
lab=$(realpath "${2:?database lab}")
src="$base/source"
export KBUILD_BUILD_USER=proj63 KBUILD_BUILD_HOST=route-probe KBUILD_BUILD_VERSION=1 KBUILD_BUILD_TIMESTAMP='2025-12-01 00:00:00 UTC'
for arm in native mutex-only; do
 b="$lab/build-$arm"
 mkdir "$b"
 cp "$base/build-$arm/.config" "$b/"
 "$src/scripts/config" --file "$b/.config" -e FILE_LOCKING -e POSIX_TIMERS
 km=(make -s --no-print-directory -C "$src" O="$b" ARCH=x86_64)
 "${km[@]}" olddefconfig > "$b/configure.log" 2>&1
 diff -u "$base/build-$arm/.config" "$b/.config" > "$b/db-abi.diff" || test "$?" = 1
 printf 'CONFIG_%s=y\n' FILE_LOCKING POSIX_TIMERS | while read -r key; do grep -Fqx "$key" "$b/.config"; done
 "${km[@]}" -j"${JOBS:-12}" bzImage > "$b/compile.log" 2>&1 || { tail -35 "$b/compile.log"; exit 1; }
 sha256sum "$b/.config" "$b/arch/x86/boot/bzImage" | tee -a "$lab/kernel-inputs.sha256"
done
diff -u "$lab/build-native/.config" "$lab/build-mutex-only/.config" > "$lab/single-config.diff" || test "$?" = 1
python3 - "$lab/single-config.diff" <<'PY'
from pathlib import Path
import sys
d=Path(sys.argv[1]).read_text().splitlines()
changes=[s for s in d if s.startswith(("+","-")) and not s.startswith(("+++","---"))]
assert changes==["-# CONFIG_PROJ63_MUTEX_PI is not set","+CONFIG_PROJ63_MUTEX_PI=y"], changes
PY
