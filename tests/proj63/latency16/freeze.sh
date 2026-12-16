#!/bin/bash
# Snapshot the actual linked image, flags and symbols before the next increment.
set -euo pipefail
t=$(realpath "$(dirname "$0")")
cd "$t/../../.."
r=$PWD/results/dec16
a=$1
dir=$r/images/$2/$a
src=$r/$a
o=$r/obj-$a
mkdir -p "$(dirname "$dir")"
mkdir "$dir"
cp "$o"/{.config,System.map,include/generated/compile.h,arch/x86/boot/bzImage} "$dir"
cp "$src/kernel/locking/p63bench.c" "$dir/bench.c"
if [[ ${LOCAL_CASE:-0} == 1 ]]; then
 patch -s --batch -o - "$t/bench.c" < "$t/local.patch" | cmp "$dir/bench.c" -
else
 cmp "$dir/bench.c" "$t/bench.c"
fi
if [[ $a == C ]]; then cp "$src/.candidate.json" "$dir/candidate.json"; fi
mkdir "$dir/commands"
for obj in p63bench mutex rtmutex_api rwsem p63fair p63regress p63guard; do
 f=$o/kernel/locking/.$obj.o.cmd
 if test -f "$f"; then cp "$f" "$dir/commands/$obj.cmd"; fi
done
ar t "$o/kernel/locking/built-in.a" >"$dir/members.txt"
grep -q 'p63bench.o' "$dir/members.txt"
objdump -dr "$o/kernel/locking/p63bench.o" >"$dir/bench.asm"
( cd "$src"; sha256sum kernel/locking/{rwsem.c,rwbase_rt.c,rtmutex.c,rtmutex_api.c,mutex.c,Makefile,p63bench.c} include/linux/{mutex.h,rwsem.h,rwlock.h} ) >"$dir/source.sha256"
( cd "$dir"; sha256sum .config System.map compile.h bzImage bench.c commands/* members.txt bench.asm source.sha256 >SHA256SUMS )
