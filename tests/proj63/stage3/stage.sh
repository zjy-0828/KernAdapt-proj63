#!/bin/bash
# SPDX-License-Identifier: MIT
# Local, AI-assisted. Call inside the existing host-heavy.lock lease.
set -euo pipefail
t=$(realpath "$(dirname "$0")")
cd "$t/../../.."
: "${KA_LAB:?choose a private lab}"
: "${KA_RUN:?choose a new output}"
test ! -e "$KA_RUN"
mkdir -p "$KA_RUN"
l=$KA_LAB/linux
export PYTHONDONTWRITEBYTECODE=1 LC_ALL=C
git rev-parse HEAD > "$KA_RUN/checkout"
git status --short > "$KA_RUN/worktree"
date -Is > "$KA_RUN/begin"
cat /proc/sys/kernel/random/boot_id > "$KA_RUN/boot-id"
if [[ $1 == prepare ]]; then
  test ! -e "$l"
  # GNU patch creates .orig files on offset matches even with zero fuzz.
  # Limit this setting to a clean extraction. Keep all hash and reject checks.
  (
    patch() { command patch --no-backup-if-mismatch "$@"; }
    export -f patch
    bash tests/proj63/kernadapt-cooperation/prepare.sh
  )
  cd "$l"
  files=(kernel/locking/{rtmutex,rwsem}.c fs/udf/{Kconfig,udf_sb.h,inode.c,super.c})
  sha256sum "${files[@]}" > "$KA_RUN/before"
  for patchfile in claim signal udf; do
    patch --no-backup-if-mismatch -p1 --batch --fuzz=0 --forward < "$t/$patchfile.patch"
  done
  sha256sum "${files[@]}" > "$KA_RUN/after"
  for patchfile in udf signal claim; do
    patch --no-backup-if-mismatch -p1 --batch --fuzz=0 --reverse < "$t/$patchfile.patch"
  done
  sha256sum -c "$KA_RUN/before"
  sha256sum -c "$KA_LAB/lock-files.sha256"
  for patchfile in claim signal udf; do
    patch --no-backup-if-mismatch -p1 --batch --fuzz=0 --forward < "$t/$patchfile.patch"
  done
  sha256sum -c "$KA_RUN/after"
  if find kernel/locking fs/udf \( -name '*.orig' -o -name '*.rej' \) | grep .; then exit 1; fi
  sha256sum "$t/"{claim,signal,udf}.patch > "$KA_RUN/patches"
  cp "$KA_RUN/after" "$KA_LAB/functional.sha256"
  cp kernel/locking/Makefile "$KA_LAB/Makefile.F"
  for p in claim signal udf; do
    perl scripts/checkpatch.pl --no-tree --strict --no-signoff "$t/$p.patch" > "$KA_RUN/check-$p" 2>&1 || echo "review $p"
  done
  exit 0
fi
[[ $1 =~ ^[01]{5}$ && $2 =~ ^[01]{2}$ ]]
bits=$1; flags=$2; shift 2
o=${KA_OBJ:-$KA_RUN/obj}
mkdir -p "$o"
cp "$t/debug.config" "$o/.config"
kcfg() { "$l/scripts/config" --file "$o/.config" "$@"; }
fields=(MUTEX_PI RWSEM_PI RWSEM_READER_PI RWLOCK_PI RWLOCK_READER_PI)
for i in 0 1 2 3 4; do
  op=-d; if [[ ${bits:i:1} == 1 ]]; then op=-e; fi
  kcfg "$op" "PROJ63_${fields[i]}"
done
if [[ $flags != 11 ]]; then
  kcfg -d PROVE_LOCKING -d LOCK_STAT -d DEBUG_WW_MUTEX_SLOWPATH -d DEBUG_LOCK_ALLOC -d DEBUG_ATOMIC_SLEEP -d DEBUG_RT_MUTEXES -d DEBUG_MUTEXES -d DEBUG_RWSEMS -d DEBUG_PREEMPT
  if [[ $flags == 1* ]]; then kcfg -e DEBUG_LOCK_ALLOC -e DEBUG_RWSEMS; fi
  if [[ $flags == 01 ]]; then kcfg -e DEBUG_MUTEXES -e DEBUG_RT_MUTEXES -e DEBUG_RWSEMS; fi
  if [[ $flags == *0 ]]; then kcfg -d DETECT_HUNG_TASK_BLOCKER; fi
fi
if [[ -n ${KA_UDF:-} ]]; then
  kcfg -e MULTIUSER -e BLOCK -e BLK_DEV -e UDF_FS -e PCI -e VIRTIO_MENU -e VIRTIO_PCI -e VIRTIO_BLK -e DEVTMPFS -e PROC_FS -e TMPFS -e SHMEM
  if [[ $KA_UDF == native ]]; then kcfg -d PROJ63_UDF_CRED_RWLOCK; else kcfg -e PROJ63_UDF_CRED_RWLOCK; fi
fi
cd "$l"
sha256sum -c "$KA_LAB/functional.sha256"
cp "$KA_LAB/Makefile.F" kernel/locking/Makefile
for f in "$@"; do
  file=$t/$f.c
  if [[ ! -f $file ]]; then file=$t/../latency16/$f.c; fi
  cp "$file" "kernel/locking/ka3_$f.c"
  cp "$file" "$KA_RUN/ka3_$f.c"
  echo "obj-y += ka3_$f.o" >> kernel/locking/Makefile
done
if [[ -n ${KA_LEGACY:-} ]]; then
  # Byte-identical legacy fixtures, with one opt-in wrapper for compat.
  obj=kernel/locking
  list=(proj63_typed_reader_fixture)
  if [[ $KA_LEGACY == on || $KA_LEGACY == off ]]; then
    cmp "$obj/proj63_rwsem_fixture.c" "$t/../rwsem-vm/fixture.c"
    cmp "$obj/proj63_rwlock_fixture.c" "$t/../rwlock-vm/fixture.c"
    cp "$t/../mutex-vm/proj63_fixture.c" "$obj/ka3_mutex.c"
    sed '/^late_initcall(compat);$/d' "$t/../compat-fair-vm/compat.c" > "$obj/ka3_compat.c"
    cat >> "$obj/ka3_compat.c" <<'EOF'
static bool do_compat;
static int __init pick_compat(char *s)
{
	do_compat = !strcmp(s, "1");
	return 1;
}
__setup("ka_compat=", pick_compat);
static int __init optional_compat(void)
{
	return do_compat ? compat() : 0;
}
late_initcall(optional_compat);
EOF
    list+=(ka3_mutex proj63_rwsem_fixture proj63_rwlock_fixture ka3_compat)
  fi
  for x in "${list[@]}"; do
    echo "obj-y += $x.o" >> "$obj/Makefile"
    cp "$obj/$x.c" "$KA_RUN/"
  done
fi
make O="$o" olddefconfig
for i in 0 1 2 3 4; do
  x=0; if grep -qx "CONFIG_PROJ63_${fields[i]}=y" "$o/.config"; then x=1; fi
  [[ $x == "${bits:i:1}" ]] || { echo "Unexpected ${fields[i]}=$x"; exit 2; }
done
for f in DEBUG_LOCK_ALLOC DETECT_HUNG_TASK_BLOCKER; do
  x=0; if grep -qx "CONFIG_$f=y" "$o/.config"; then x=1; fi
  [[ $x == "${flags:0:1}" ]] || { echo "Unexpected $f=$x"; exit 2; }
  flags=${flags:1}
done
if [[ -n ${KA_UDF:-} ]]; then
  for f in MULTIUSER BLOCK UDF_FS VIRTIO_PCI VIRTIO_BLK DEVTMPFS TMPFS FUTEX QUEUED_RWLOCKS PREEMPT_COUNT RT_MUTEXES; do
    grep -qx "CONFIG_$f=y" "$o/.config" || { echo "Missing $f"; exit 2; }
  done
  if [[ $KA_UDF != native ]]; then grep -qx CONFIG_PROJ63_UDF_CRED_RWLOCK=y "$o/.config"; fi
  if [[ -n ${KA_UDF_DIAG:-} ]]; then patch -p1 --batch --fuzz=0 --forward < "${KA_DIAG_PATCH:-$t/udf-diag.patch}"; fi
fi
make O="$o" -j16 bzImage modules
cp "$o/arch/x86/boot/bzImage" "$o/.config" "$o/System.map" "$o/Module.symvers" kernel/locking/{rwsem.c,rwbase_rt.c,rtmutex.c,Makefile} "$KA_RUN/"
if [[ -n ${KA_UDF:-} ]]; then
  cp fs/udf/{Kconfig,udf_sb.h,inode.c,super.c} "$KA_RUN/"
  if [[ -n ${KA_UDF_DIAG:-} ]]; then patch -R -p1 --batch --fuzz=0 < "${KA_DIAG_PATCH:-$t/udf-diag.patch}"; fi
fi
sha256sum -c "$KA_LAB/functional.sha256"
cd "$KA_RUN"
sha256sum .config bzImage System.map Module.symvers Makefile *.c > files.sha256
date -Is > built
