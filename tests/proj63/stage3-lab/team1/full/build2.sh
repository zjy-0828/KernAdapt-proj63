#!/bin/bash
# SPDX-License-Identifier: MIT
# #12 diagnostic only. The controller owns the fd 9 lease.
set -euo pipefail
export LC_ALL=C PYTHONDONTWRITEBYTECODE=1
here=$(realpath "$(dirname "$0")")
export S=$(realpath "$here/../..")
[[ $# == 1 && $1 =~ ^[a-zA-Z0-9][a-zA-Z0-9_-]{0,35}$ ]]
[[ "$here" == "$S/team1/full" ]]
[[ /proc/self/fd/9 -ef "$HOME/.cache/kernadapt-proj63/host-heavy.lock" ]]
flock -xn 9
d=$here/$1
mkdir "$d"
trap 'echo $? > "$d/build.rc"' EXIT
date -Is > "$d/build.started"
git -C "$S/repo" rev-parse HEAD > "$d/revision"
git -C "$S/repo" status --short > "$d/worktree"
python3 -IB "$here/compose2.py" "$d/src"
# The generated stage.sh still applies and reverses the temporary diagnostic.
# Give it a private copy to make interrupted builds harmless to the source.
export KA_LAB=$d/lab KA_DIAG_PATCH=$d/src/supplement.patch
unset KA_OBJ KA_LEGACY
[[ ! -e "$S/candidate/linux/fs/udf/ka_diag.c" ]]
[[ ! -e "$S/candidate/linux/include/linux/proj63_thread_rwlock_reader_ops.h" ]]
cp -a --reflink=auto "$S/candidate" "$KA_LAB"
cd "$KA_LAB/linux"
sha256sum -c "$KA_LAB/functional.sha256"
sha256sum fs/udf/{Kconfig,Makefile,udf_sb.h,inode.c,super.c,file.c} > "$d/udf-before.sha256"
cp "$KA_LAB/functional.sha256" "$d/functional.sha256"
cp scripts/extract-ikconfig "$d/extract-ikconfig"
cd "$d"
gcc -static -pthread -O2 -Wall -Wextra -Werror src/init.c -o init 2>&1 | tee init.build.log
for spec in reader:11111 spin:11100; do
  arm=${spec%:*}
  bits=${spec#*:}
  cp "$S/u01-$arm/.config" "$arm.before.config"
  KA_UDF="$arm" KA_UDF_DIAG=ops KA_RUN="$d/$arm" bash src/stage.sh "$bits" 11 2>&1 | tee "$arm.build.log"
  (
    cd "$KA_LAB/linux"
    sha256sum -c "$d/udf-before.sha256"
    sha256sum -c "$d/functional.sha256"
    cmp "$KA_LAB/Makefile.F" kernel/locking/Makefile
    test ! -e fs/udf/ka_diag.c
    test ! -e fs/udf/ka_diag.h
    test ! -e include/linux/proj63_thread_rwlock_reader_ops.h
  ) > "$arm.restored"
  bash extract-ikconfig "$arm/bzImage" > "$arm.embedded"
  cmp "$arm.embedded" "$arm/.config"
  diff -u "$arm.before.config" "$arm/.config" > "$arm.config.diff" || test $? = 1
done
diff -u reader/.config spin/.config > arms.config.diff || test $? = 1
printf 'dir /dev 755 0 0\nnod /dev/console 600 0 0 c 5 1\nfile /init %s/init 755 0 0\n' "$d" > list
reader/obj/usr/gen_init_cpio list > full.cpio
date -Is > build.finished
python3 -IB src/drive.py --seal
