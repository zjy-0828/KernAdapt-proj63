#!/bin/bash
# SPDX-License-Identifier: MIT
# Isolated build. Original press03 and candidate lab are never used for writes.
set -euo pipefail
: "$S" "$T"
[[ /proc/$$/fd/9 -ef "$HOME/.cache/kernadapt-proj63/host-heavy.lock" ]]
flock -xn 9
cd "$S/final-repo"
base=$S/$1
script=$(realpath "$(dirname "$0")")
mkdir "$base"
export KA_LAB=$base/lab
KA_RUN=$base/prepare bash "$T/stage.sh" prepare
ref=$S/press03-R
(cd "$ref"; sha256sum --quiet -c files.sha256)
cmp "$S/candidate/functional.sha256" "$KA_LAB/functional.sha256"
for f in rwsem.c rwbase_rt.c rtmutex.c; do cmp "$ref/$f" "$KA_LAB/linux/kernel/locking/$f"; done
mkdir "$base/tools"
mkdir "$base/spec"
cp -r "$S/first01/spec/P" "$base/spec/P"
sed -i 's/ktime_get_ns() + 2000000ULL/ktime_get_ns() + 4000000ULL/' "$base/spec/P/rwsem.c"
grep -q 'ktime_get_ns() + 4000000ULL' "$base/spec/P/rwsem.c"
diff -u --label a/kernel/locking/rwsem.c --label b/kernel/locking/rwsem.c "$ref/rwsem.c" "$base/spec/P/rwsem.c" > "$base/spec/P/arm.patch" || test $? = 1
# Relocate only the test input directory; all kernel and module flags stay frozen.
sed 's|^cd "$t/../../.."|cd "$S/final-repo"|' "$T/stage.sh" > "$base/tools/stage.sh"
grep -Fqx 'cd "$S/final-repo"' "$base/tools/stage.sh"
cp "$T/debug.config" "$base/tools/"
for arm in P; do
  src=$base/spec/$arm
  cp "$src/ka3_pressure.c" "$base/tools/pressure.c"
  (
    cd "$KA_LAB/linux"
    for f in rwsem.c rwbase_rt.c; do cp "$src/$f" "kernel/locking/$f"; done
    sha256sum kernel/locking/{rtmutex,rwsem}.c fs/udf/{Kconfig,udf_sb.h,inode.c,super.c} > "$KA_LAB/functional.sha256"
    for f in rwsem.c rwbase_rt.c; do cmp "$src/$f" "kernel/locking/$f"; done
  )
  KA_RUN=$base/$arm bash "$base/tools/stage.sh" 01100 00 pressure
  (
    cd "$base/$arm"
    for f in rwsem.c rwbase_rt.c ka3_pressure.c; do cmp "$src/$f" "$f"; done
    for f in .config Makefile rtmutex.c; do cmp "$ref/$f" "$f"; done
    sha256sum -c files.sha256
    bash "$KA_LAB/linux/scripts/extract-ikconfig" bzImage > embedded.config
    cmp .config embedded.config
  )
done
