#!/usr/bin/env bash
# Install the instrumentation in a disposable, already patched Linux source tree.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd -P)
src=$(realpath "${1:?supply the disposable patched source tree}")
test "$#" -eq 1
grep -q 'define PROJ63_RWSEM_GRANT_BATCH ' "$src/include/linux/rwsem.h"
out="$src/kernel/locking/proj63_progress_check.c"
if test -e "$out"; then
    cmp "$here/fixture.c" "$out"
else
    install -m644 "$here/fixture.c" "$out"
fi
line='obj-y += proj63_progress_check.o'
grep -Fxq "$line" "$src/kernel/locking/Makefile" || echo "$line" >> "$src/kernel/locking/Makefile"
sha256sum "$out" "$here/judge.py"
