#!/usr/bin/env bash
set -euo pipefail
lab=$(realpath "${1:?completed route-mutex-action lab}")
here=$(cd "$(dirname "$0")" && pwd -P)
src="$lab/source"
b="$lab/build-mutex-only"
[[ $# == 1 && ! -e "$b" ]]
cmp "$here/fixture.c" "$src/kernel/locking/proj63_mutex_action.c"
mkdir "$b"
cp "$lab/build-native/.config" "$b/"
"$src/scripts/config" --file "$b/.config" --enable PROJ63_MUTEX_PI
export KBUILD_BUILD_USER=proj63 KBUILD_BUILD_HOST=route-probe KBUILD_BUILD_VERSION=1 KBUILD_BUILD_TIMESTAMP='2025-12-01 00:00:00 UTC'
km=(make -s --no-print-directory -C "$src" O="$b" ARCH=x86_64)
"${km[@]}" olddefconfig > "$b/configure.log" 2>&1
diff -u "$lab/build-native/.config" "$b/.config" > "$b/config.diff" || test "$?" = 1
python3 - "$b/config.diff" <<'PY'
from pathlib import Path
import sys
changes = [s for s in Path(sys.argv[1]).read_text().splitlines()
           if s.startswith(("+", "-")) and not s.startswith(("+++", "---"))]
assert changes == ["-# CONFIG_PROJ63_MUTEX_PI is not set", "+CONFIG_PROJ63_MUTEX_PI=y"], changes
PY
"${km[@]}" -j"${JOBS:-12}" bzImage > "$b/compile.log" 2>&1 || { tail -30 "$b/compile.log"; exit 1; }
sha256sum "$b/.config" "$b/arch/x86/boot/bzImage" "$src/kernel/locking/proj63_mutex_action.c" > "$b/frozen.sha256"
