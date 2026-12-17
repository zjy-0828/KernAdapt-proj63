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
if [[ ${EVENTS:-0} == 1 ]]; then o=$o-events; fi
mkdir -p "$(dirname "$dir")"
mkdir "$dir"
cp "$o"/{.config,System.map,include/generated/compile.h,arch/x86/boot/bzImage} "$dir"
cp "$src/kernel/locking/p63bench.c" "$dir/bench.c"
"$t/fixture.sh" | cmp "$dir/bench.c" -
if [[ ${EVENTS:-0} == 1 ]]; then
 cp "$src/kernel/locking/p63events.h" "$src/Kconfig.p63events" "$dir"
fi
if [[ $a == C || $a == Z ]]; then cp "$src/.candidate.json" "$dir/candidate.json"; fi
mkdir "$dir/commands"
for obj in p63bench mutex rtmutex_api rwsem p63fair p63regress p63guard p63admission p63chain_check p63gate_poll_check p63reorder_check p63late_check p63count_check p63spin_check p63peer_check p63wake_check p63assist_check p63mixed_check p63release_check; do
 f=$o/kernel/locking/.$obj.o.cmd
 if test -f "$f"; then cp "$f" "$dir/commands/$obj.cmd"; fi
done
ar t "$o/kernel/locking/built-in.a" >"$dir/members.txt"
grep -q 'p63bench.o' "$dir/members.txt"
nm -n -S --defined-only "$o/kernel/locking/p63bench.o" >"$dir/bench.nm"
objdump -dr "$o/kernel/locking/p63bench.o" >"$dir/bench.asm"
( cd "$src"; sha256sum kernel/locking/{rwsem.c,rwbase_rt.c,rtmutex.c,rtmutex_api.c,rtmutex_common.h,mutex.c,Makefile,p63bench.c} include/linux/{mutex.h,rwsem.h,rwlock.h} ) >"$dir/source.sha256"
if [[ $a != N ]]; then
 (cd "$src"; sha256sum include/linux/proj63_thread_rwlock_reader.h) >>"$dir/source.sha256"
fi
for name in fair regress guard admission chain_check gate_poll_check reorder_check late_check count_check spin_check peer_check wake_check assist_check mixed_check release_check; do
 if grep -q "p63$name.o$" "$dir/members.txt"; then
  (cd "$src"; sha256sum "kernel/locking/p63$name.c") >>"$dir/source.sha256"
  cp "$src/kernel/locking/p63$name.c" "$dir/$name.c"
 fi
done
( cd "$dir"; sha256sum .config System.map compile.h bzImage *.c commands/* members.txt bench.asm bench.nm source.sha256 >SHA256SUMS
  if [[ -f p63events.h ]]; then sha256sum p63events.h Kconfig.p63events >>SHA256SUMS; fi
  if [[ -f candidate.json ]]; then sha256sum candidate.json >>SHA256SUMS; fi )
