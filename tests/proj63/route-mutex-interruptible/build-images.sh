#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd -P)
base=$(realpath "${1:?route-mutex-action-r1 source and builds}")
out=$(realpath -m "${2:?new kernel build directory}")
[[ $# == 2 && ! -e "$out" ]]
mkdir -p "$out"
src="$out/source"
cp -a --reflink=auto "$base/source" "$src"
cp "$here/fixture.c" "$src/kernel/locking/proj63_mutex_interruptible.c"
python3 - "$here/../mutex-vm/proj63_fixture.c" "$src/kernel/locking/proj63_original_mutex_fixture.inc" <<'PYGEN'
import sys
from pathlib import Path
original=Path(sys.argv[1]).read_text()
before="static int __init proj63_measure(void)"
entry="late_initcall(proj63_measure);"
assert original.count(before)==1 and original.count(entry)==1
Path(sys.argv[2]).write_text(original.replace(before,"static int proj63_measure(void)").replace(entry,""))
PYGEN
printf 'obj-y += proj63_mutex_interruptible.o\n' >> "$src/kernel/locking/Makefile"
export KBUILD_BUILD_USER=proj63 KBUILD_BUILD_HOST=route-probe KBUILD_BUILD_VERSION=1 KBUILD_BUILD_TIMESTAMP='2025-12-01 00:00:00 UTC'
for arm in native pi; do
    b="$out/build-$arm"
    ref=build-native
    if [[ "$arm" = pi ]]; then ref=build-mutex-only; fi
    mkdir "$b"
    cp "$base/$ref/.config" "$b/.config"
    cmd=(make -s -C "$src" O="$b" ARCH=x86_64)
    "${cmd[@]}" olddefconfig >"$b/configure.log" 2>&1
    cmp "$base/$ref/.config" "$b/.config"
    "${cmd[@]}" -j"${JOBS:-10}" bzImage >"$b/compile.log" 2>&1 || { tail -60 "$b/compile.log"; exit 1; }
    sha256sum "$b/.config" "$b/arch/x86/boot/bzImage" >> "$out/inputs.sha256"
done
diff -u "$out/build-native/.config" "$out/build-pi/.config" >"$out/config.diff" || test "$?" = 1
python3 - "$out/config.diff" <<'PY'
import sys
from pathlib import Path
delta=[s for s in Path(sys.argv[1]).read_text().splitlines() if s.startswith(('+','-')) and not s.startswith(('+++','---'))]
assert delta==['-# CONFIG_PROJ63_MUTEX_PI is not set','+CONFIG_PROJ63_MUTEX_PI=y'],delta
PY
sha256sum "$src/kernel/locking"/{proj63_mutex_interruptible,proj63_mutex_action,mutex,rtmutex,rtmutex_api}.c >> "$out/inputs.sha256"
sha256sum "$here/../mutex-vm/proj63_fixture.c" "$src/kernel/locking/proj63_original_mutex_fixture.inc" >> "$out/inputs.sha256"
